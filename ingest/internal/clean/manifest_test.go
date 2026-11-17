package clean

import "testing"

func TestParseManifestTOML(t *testing.T) {
	raw := `
# comment
[[document]]
id = "doc-empty"
title = "Empty"
publisher = "NDMA"
lang = "en"
url = ""
hazards = ["flood"]

[[document]]
id = "doc-live"
title = "Kerala Flood Advisory"
publisher = "KSDMA"
lang = "ml"
url = "https://sdma.kerala.gov.in/floods.html"
published_date = "2026-07-01"
hazards = ["flood", "landslide"]
`
	docs := ParseManifestTOML(raw)
	if len(docs) != 2 {
		t.Fatalf("expected 2 docs, got %d", len(docs))
	}
	if docs[0].URL != "" || docs[1].ID != "doc-live" || docs[1].Lang != "ml" {
		t.Fatalf("unexpected docs: %#v", docs)
	}
	if len(docs[1].Hazards) != 2 || docs[1].Hazards[1] != "landslide" {
		t.Fatalf("unexpected hazards: %#v", docs[1].Hazards)
	}
}
