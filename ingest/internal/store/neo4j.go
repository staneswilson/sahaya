package store

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"sahaya/ingest/internal/clean"
)

// Neo4jClient writes Kerala topology, documents, and superseded live facts via Neo4j HTTP Query API v2.
type Neo4jClient struct {
	BaseURL  string // e.g. https://<dbid>.databases.neo4j.io
	Database string // defaults to "neo4j"
	User     string
	Password string
	Client   *http.Client
}

type AdminDistrict struct {
	Name          string              `json:"name"`
	Taluks        []string            `json:"taluks"`
	TalukVillages map[string][]string `json:"taluk_villages"`
}

// EnsureSchema creates uniqueness constraints idempotently in Neo4j.
func (n *Neo4jClient) EnsureSchema(ctx context.Context) error {
	constraints := []string{
		"CREATE CONSTRAINT district_name IF NOT EXISTS FOR (d:District) REQUIRE d.name IS UNIQUE",
		"CREATE CONSTRAINT taluk_id IF NOT EXISTS FOR (t:Taluk) REQUIRE t.id IS UNIQUE",
		"CREATE CONSTRAINT village_id IF NOT EXISTS FOR (v:Village) REQUIRE v.id IS UNIQUE",
		"CREATE CONSTRAINT hazard_name IF NOT EXISTS FOR (h:HazardType) REQUIRE h.name IS UNIQUE",
		"CREATE CONSTRAINT document_id IF NOT EXISTS FOR (doc:Document) REQUIRE doc.doc_id IS UNIQUE",
	}
	for _, stmt := range constraints {
		if err := n.exec(ctx, stmt, nil); err != nil {
			return err
		}
	}
	return nil
}

// SeedAdminTopology ensures District -> Taluk -> Village topology exists idempotently.
func (n *Neo4jClient) SeedAdminTopology(ctx context.Context, districts []AdminDistrict) error {
	talukCypher := `
UNWIND $districts AS d
MERGE (dist:District {name: d.name})
WITH dist, d
UNWIND d.taluks AS talukName
MERGE (t:Taluk {id: d.name + ':' + talukName})
SET t.name = talukName, t.district = d.name
MERGE (dist)-[:HAS_TALUK]->(t)
`
	if err := n.exec(ctx, talukCypher, map[string]any{"districts": districts}); err != nil {
		return err
	}

	type villageRow struct {
		TalukID string `json:"taluk_id"`
		ID      string `json:"id"`
		Name    string `json:"name"`
	}
	var villages []villageRow
	for _, d := range districts {
		for taluk, vList := range d.TalukVillages {
			talukID := d.Name + ":" + taluk
			for _, v := range vList {
				villages = append(villages, villageRow{
					TalukID: talukID,
					ID:      talukID + ":" + v,
					Name:    v,
				})
			}
		}
	}
	if len(villages) == 0 {
		return nil
	}
	villageCypher := `
UNWIND $villages AS v
MATCH (t:Taluk {id: v.taluk_id})
MERGE (vil:Village {id: v.id})
SET vil.name = v.name, vil.taluk_id = v.taluk_id
MERGE (t)-[:HAS_VILLAGE]->(vil)
`
	return n.exec(ctx, villageCypher, map[string]any{"villages": villages})
}

// SyncDocuments upserts Document nodes and Document -[:ABOUT]-> HazardType edges.
func (n *Neo4jClient) SyncDocuments(ctx context.Context, docs []DocumentPayload) error {
	if len(docs) == 0 {
		return nil
	}
	cypher := `
UNWIND $docs AS d
MERGE (doc:Document {doc_id: d.doc_id})
SET doc.title = d.title,
    doc.lang = d.lang,
    doc.publisher = d.publisher,
    doc.source_url = d.source_url,
    doc.fetched_at = d.retrieved_at
WITH doc, d
UNWIND d.hazards AS hazardName
MERGE (h:HazardType {name: toLower(hazardName)})
MERGE (doc)-[:ABOUT]->(h)
`
	return n.exec(ctx, cypher, map[string]any{"docs": docs})
}

// SyncAlerts marks prior active alerts superseded (never deleting them) and creates current Alert nodes.
func (n *Neo4jClient) SyncAlerts(ctx context.Context, feed clean.LiveFeed) error {
	cypher := `
MATCH (old:Alert)
WHERE old.superseded_at IS NULL
SET old.superseded_at = datetime($fetched_at)
WITH count(old) AS _
UNWIND $records AS r
MATCH (d:District {name: r.district})
CREATE (a:Alert {
    id: r.district + ':' + r.level + ':' + $fetched_at,
    level: r.level,
    hazard: r.hazard,
    valid_for: r.valid_for,
    issued_at: r.issued_at,
    source_url: coalesce(r.source_url, $source_url),
    fetched_at: $fetched_at
})
CREATE (a)-[:COVERS]->(d)
`
	return n.exec(ctx, cypher, map[string]any{
		"fetched_at": feed.FetchedAt,
		"source_url": feed.Source.URL,
		"records":    feed.Records,
	})
}

// SyncCamps marks prior active camps superseded and creates current Camp nodes linked to Taluks.
func (n *Neo4jClient) SyncCamps(ctx context.Context, feed clean.LiveFeed) error {
	cypher := `
MATCH (old:Camp)
WHERE old.superseded_at IS NULL
SET old.superseded_at = datetime($fetched_at)
WITH count(old) AS _
UNWIND $records AS r
MERGE (d:District {name: r.district})
MERGE (t:Taluk {id: r.district + ':' + coalesce(r.taluk, r.district)})
ON CREATE SET t.name = coalesce(r.taluk, r.district), t.district = r.district
MERGE (d)-[:HAS_TALUK]->(t)
CREATE (c:Camp {
    id: r.district + ':' + r.name + ':' + $fetched_at,
    name: r.name,
    address: r.address,
    status: coalesce(r.status, 'open'),
    as_of: r.as_of,
    source_url: coalesce(r.source_url, $source_url),
    fetched_at: $fetched_at
})
CREATE (c)-[:IN]->(t)
`
	return n.exec(ctx, cypher, map[string]any{
		"fetched_at": feed.FetchedAt,
		"source_url": feed.Source.URL,
		"records":    feed.Records,
	})
}

// SyncRiverLevels marks prior active river observations superseded and writes latest readings.
func (n *Neo4jClient) SyncRiverLevels(ctx context.Context, feed clean.LiveFeed) error {
	cypher := `
MATCH (old:RiverStation)
WHERE old.superseded_at IS NULL
SET old.superseded_at = datetime($fetched_at)
WITH count(old) AS _
UNWIND $records AS r
MERGE (d:District {name: coalesce(r.district, 'Unknown')})
MERGE (t:Taluk {id: coalesce(r.district, 'Unknown') + ':' + coalesce(r.taluk, coalesce(r.district, 'Unknown'))})
ON CREATE SET t.name = coalesce(r.taluk, coalesce(r.district, 'Unknown')), t.district = r.district
MERGE (d)-[:HAS_TALUK]->(t)
CREATE (rs:RiverStation {
    id: r.station + ':' + $fetched_at,
    name: r.station,
    river: r.river,
    level_m: r.level_m,
    warning_level_m: r.warning_level_m,
    danger_level_m: r.danger_level_m,
    observed_at: r.observed_at,
    source_url: coalesce(r.source_url, $source_url),
    fetched_at: $fetched_at
})
CREATE (rs)-[:NEAR]->(t)
`
	return n.exec(ctx, cypher, map[string]any{
		"fetched_at": feed.FetchedAt,
		"source_url": feed.Source.URL,
		"records":    feed.Records,
	})
}

func (n *Neo4jClient) exec(ctx context.Context, cypher string, params map[string]any) error {
	if n.BaseURL == "" {
		return nil
	}
	db := n.Database
	if db == "" {
		db = "neo4j"
	}
	base := strings.TrimRight(n.BaseURL, "/")
	base = strings.Replace(base, "neo4j+s://", "https://", 1)
	base = strings.Replace(base, "bolt://", "http://", 1)
	endpoint := fmt.Sprintf("%s/db/%s/query/v2", base, db)

	payload := map[string]any{"statement": cypher}
	if params != nil {
		payload["parameters"] = params
	}
	bodyBytes, err := json.Marshal(payload)
	if err != nil {
		return err
	}

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(bodyBytes))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	creds := base64.StdEncoding.EncodeToString([]byte(n.User + ":" + n.Password))
	req.Header.Set("Authorization", "Basic "+creds)

	client := n.Client
	if client == nil {
		client = &http.Client{Timeout: 15 * time.Second}
	}
	resp, err := client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		msg, _ := io.ReadAll(io.LimitReader(resp.Body, 1024))
		return fmt.Errorf("neo4j query returned %d: %s", resp.StatusCode, string(msg))
	}
	return nil
}
