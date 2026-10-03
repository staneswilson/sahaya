# Data sources

Sahaya answers only from official, public sources. No agent fetches the open
web; everything goes through the ingestion step (Python downloader in phase 1,
Go service from phase 2) and is stored with its source URL and fetch date.

Before adding a source, open its terms of use / copyright / website policy page
and record what it says below. If the terms are unclear, email the publisher or
leave the source out. Fetchers are rate-limited (one request every few seconds)
and identify themselves with a plain user agent.

| Source | What we use | URL | Terms checked | Scraping allowed? | Notes |
|---|---|---|---|---|---|
| KSDMA (Kerala State Disaster Management Authority) | Orange book, do's and don'ts (English and Malayalam), district alerts, relief camp lists | https://sdma.kerala.gov.in | TODO | TODO | Primary source for Kerala; publishes in Malayalam |
| IMD (India Meteorological Department) | District-level colour-coded warnings, cyclone bulletins | https://mausam.imd.gov.in | TODO | TODO | Check whether district warnings are offered as a feed before scraping |
| NDMA (National Disaster Management Authority) | National guidelines on floods, cyclones, landslides; do's and don'ts | https://ndma.gov.in | TODO | TODO | Guideline PDFs are the backbone of the guidance corpus |
| CWC (Central Water Commission) | Flood forecasts, river station levels vs warning/danger levels | https://cwc.gov.in | TODO | TODO | Look for the official flood forecast portal / bulletin format |

## How to fill in "Terms checked"

Write the date you read the policy page, the page URL, and a one-line summary
(for example "content may be reproduced with attribution; no automated access
clause"). Government of India sites often follow the website policy template
from the Guidelines for Indian Government Websites; data published on
data.gov.in is under the Government Open Data License - India. Do not assume
either applies to a given site without reading its own policy.

## Document manifest

The list of individual documents to ingest lives in `data/manifest.toml`. Each
entry records the URL, publisher, language and publication date, and the
downloader writes the retrieval date next to the raw file.
