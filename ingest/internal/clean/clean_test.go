package clean

import "testing"

func TestNormaliseDistrict(t *testing.T) {
	cases := []struct {
		in   string
		want string
		ok   bool
	}{
		{"Trichur", "Thrissur", true},
		{"Ernakulam District", "Ernakulam", true},
		{"cochin", "Ernakulam", true},
		{"Atlantis", "", false},
	}
	for _, tc := range cases {
		got, ok := NormaliseDistrict(tc.in)
		if got != tc.want || ok != tc.ok {
			t.Fatalf("NormaliseDistrict(%q) = (%q, %v), want (%q, %v)", tc.in, got, ok, tc.want, tc.ok)
		}
	}
}

func TestStripHTML(t *testing.T) {
	raw := `<html><head><style>body{}</style><script>alert(1)</script></head><body><h1>Alert &amp; Flood</h1><p>Move   to   safety.</p></body></html>`
	got := StripHTML(raw)
	want := "Alert & Flood\nMove to safety."
	if got != want {
		t.Fatalf("StripHTML = %q, want %q", got, want)
	}
}

func TestParseAlertsFeedDropsInvalidRecords(t *testing.T) {
	raw := []byte(`{
		"source": {"name": "KSDMA", "url": "https://sdma.kerala.gov.in"},
		"records": [
			{"district": "Trichur", "level": "Red Alert", "hazard": "heavy rain"},
			{"district": "Unknown", "level": "red"},
			{"district": "Idukki", "level": "purple"}
		]
	}`)
	feed, err := ParseAlertsFeed(raw, SourceMeta{Name: "default", URL: "https://example.org"}, "2026-07-01T06:00:00Z")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(feed.Records) != 1 {
		t.Fatalf("expected 1 valid record, got %d", len(feed.Records))
	}
	if feed.Records[0]["district"] != "Thrissur" || feed.Records[0]["level"] != "red" {
		t.Fatalf("unexpected record: %#v", feed.Records[0])
	}
}

func TestParseReliefCampsAndRivers(t *testing.T) {
	campsRaw := []byte(`{"records": [{"name": "School Hall", "district": "Alleppy", "taluk": "Kuttanad"}]}`)
	camps, err := ParseReliefCampsFeed(campsRaw, SourceMeta{Name: "KSDMA", URL: "https://sdma.kerala.gov.in"}, "2026-07-01T06:00:00Z")
	if err != nil {
		t.Fatalf("camps parse error: %v", err)
	}
	if len(camps.Records) != 0 {
		t.Fatalf("expected misspelled Alleppy to be dropped, got %d", len(camps.Records))
	}

	campsRaw2 := []byte(`{"records": [{"name": "School Hall", "district": "Alleppey", "taluk": "Kuttanad"}]}`)
	camps2, err := ParseReliefCampsFeed(campsRaw2, SourceMeta{Name: "KSDMA", URL: "https://sdma.kerala.gov.in"}, "2026-07-01T06:00:00Z")
	if err != nil || len(camps2.Records) != 1 || camps2.Records[0]["district"] != "Alappuzha" {
		t.Fatalf("unexpected camps result: %#v err=%v", camps2, err)
	}

	riversRaw := []byte(`{"records": [{"station": "Arangali", "district": "Trichur", "level_m": 8.4}, {"station": ""}]}`)
	rivers, err := ParseRiverLevelsFeed(riversRaw, SourceMeta{Name: "CWC", URL: "https://cwc.gov.in"}, "2026-07-01T06:00:00Z")
	if err != nil || len(rivers.Records) != 1 || rivers.Records[0]["district"] != "Thrissur" {
		t.Fatalf("unexpected rivers result: %#v err=%v", rivers, err)
	}
}
