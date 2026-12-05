# Data sources

Sahaya answers only from official, public sources. No agent fetches the open
web; everything goes through the ingestion step (Python downloader in phase 1,
Go service from phase 2) and is stored with its source URL and fetch date.

Before adding a source, open its terms of use / copyright / website policy page
and record what it says below. If the terms require prior permission or API
registration, request it from the publisher before enabling automated
scraping or public redistribution. Fetchers are rate-limited (one request every
few seconds) and identify themselves with a plain user agent.

| Source | What we use | URL | Terms checked | Scraping allowed? | Notes |
|---|---|---|---|---|---|
| KSDMA (Kerala State Disaster Management Authority) | Orange Book 2026, Kerala State DM Plan, Malayalam advisories, daily alerts | https://sdma.kerala.gov.in | 2026-12-05: Footer on `sdma.kerala.gov.in` states *"Copyright © 2026. KERALA STATE DISASTER MANAGEMENT AUTHORITY. All rights reserved."* (`keralasdma@gmail.com`). `robots.txt` (`https://sdma.kerala.gov.in/robots.txt`, 200 OK) allows all public paths except `/wp-admin/`. | `robots.txt` allows public paths; **email `keralasdma@gmail.com` for formal redistribution permission** before public production launch | Older 2019 Malayalam PDFs (`monsoon-prepaedness.pdf`, `School-safety-booklet-1-1.pdf`) use legacy ML-Revathi fonts and extract garbled text; prefer UTF-8 HTML pages or OCR/re-verify before ingesting legacy PDFs. |
| IMD (India Meteorological Department) | Colour-coded warnings SOP (`cyclone_sop.pdf`), district warning APIs | https://mausam.imd.gov.in | 2026-12-05: `https://mausam.imd.gov.in/responsive/disclaimer.php` covers general public informational use with no warranty; `https://mausam.imd.gov.in/Forecast/marquee_data/API_doc.pdf` requires contacting Nodal Officer (`sankar.nath@imd.gov.in`) to use `https://api.imd.gov.in/api/v1/*` under IMD terms. | **No unauthenticated scraping**: `https://api.imd.gov.in/api/v1/districtwarning` returns `401 {"error":"API key missing"}`. Request API key from `sankar.nath@imd.gov.in` first. | `API_doc.pdf` and `cyclone_sop.pdf` return `200 OK` as static public PDFs. |
| NDMA (National Disaster Management Authority) | National guidelines on floods, urban floods, cyclones, landslides, relief standards, Do's & Don'ts pocketbook | https://www.ndma.gov.in | 2026-12-05: `https://www.ndma.gov.in/terms-use` and `https://www.ndma.gov.in/website-policy` state *"Material featured on this Directory may be reproduced free of charge after taking proper permission by sending a mail to us"*, reproduced accurately with source acknowledgement. | `/robots.txt` returns `403` to minimal bot UA; **send permission email to NDMA** per `terms-use` before automated redistribution. | All guideline PDFs under `https://www.ndma.gov.in/sites/default/files/PDF/Guidelines/` and `IEC/Booklets/` verified `200 OK`. |
| CWC (Central Water Commission) | Flood forecasting portal (`ffs.india-water.gov.in`), river station levels vs warning/danger levels | https://cwc.gov.in | 2026-12-05: `https://cwc.gov.in/en/copyright-policy` states *"The contents of this website may not be reproduced partially or fully, without due permission from Central Water Commission... the source must be appropriately acknowledged."* (`https://cwc.gov.in/en/terms-use`). | **Permission required** per copyright policy; `https://ffs.india-water.gov.in/robots.txt` (`200 OK`) has `Disallow:` empty, but keep `permitted: false` in `data/live_sources.json` until CWC permission is obtained. | Live river gauges live on `https://ffs.india-water.gov.in/`. |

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
downloader writes the retrieval date next to the raw file. Live feeds live in
`data/live_sources.json` and remain `permitted = false` until the corresponding
API key or publisher clearance is configured.
