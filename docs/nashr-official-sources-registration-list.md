# Official source registration list (prepared, NOT registered)

Status: verification only. Nothing here is registered, synced or scheduled. Registering a source
writes production data and starts fetching, so it needs the owner's go-ahead (phase 3 design,
section 1, step 1). Checked on 2026-12-10 with the app's own fetcher (`source_fetch.fetch_document`,
User-Agent `NashrSourceSync/1`, no redirect following beyond the fetcher's rules) and the app's own
`web` connector (`import_page`) from a non-Saudi network. A fetch failure from that network is not a
verdict on the site: a Railway-hosted sync may behave differently, so the first real sync is the final test.

## A. Ready to register as `web` sources (fetched OK, real Arabic text extracted)

| Body | Page (exact URL) | Why it is useful | Text extracted |
|---|---|---|---|
| GASTAT (stats.gov.sa) | https://www.stats.gov.sa/ar/w/methodology-and-quality-report-of-real-estate-price-index-statistics | Definitions and method of the real-estate price index | 17,765 chars |
| GASTAT | https://www.stats.gov.sa/ar/w/methodology-and-quality-report-for-construction-and-real-estate-activities-statistics | Method for construction and real-estate activity statistics (permits context) | 24,174 chars |
| GASTAT | https://www.stats.gov.sa/ar/w/cci | Construction cost index (CCI) page | 11,454 chars |
| MOMAH (momah.gov.sa) | https://momah.gov.sa/ar/node/15715 | Residential building requirements (اشتراطات إنشاء المباني السكنية) | 3,660 chars |
| MOMAH | https://momah.gov.sa/ar/node/14698 | MOMAH requirements page | 6,130 chars |
| REGA (rega.gov.sa) | https://rega.gov.sa/rega-services/platforms/real-estate-indicators/ | Real-estate indicators platform description | 8,994 chars |
| REGA | https://rei.rega.gov.sa/ar | Real-estate indicators platform (home) | 8,066 chars |

## B. Fetch works, but little usable text (register only knowing the limit)

- GASTAT release pages, for example `https://stats.gov.sa/ar/w/construction-cost-index-for-september-2026`
  and `https://stats.gov.sa/ar/w/real-estate-price-index-q1-2026`: about 4,200 characters each, almost all
  site navigation and the government banner (6 numbers in total). The actual figures sit in attached
  `.xlsx` / `.pdf` files, which the `web` connector does not read. These pages can confirm that a release
  exists and its date, not a figure.
- `https://rei.rega.gov.sa/ar`: much of the content is a loading shell plus navigation.

Matching risk: navigation words (for example «الأسعار», «الإحصاءات») appear on every GASTAT page. A candidate
about prices can match that boilerplate. Treat the suggestion score as a ranking aid only, and prefer
section A pages (real body text). A later improvement would strip repeated navigation before indexing.

## C. Could not be fetched from here (no verdict, retest from the deployment)

- sbc.gov.sa: `https://www.sbc.gov.sa/ar/Pages/default.aspx` and the editions and code-updates pages returned
  HTTP errors or a connection failure. Known fact from the owner: SBC volumes are paid to download and are
  viewed through a protected viewer, so the volumes cannot be a text source anyway.
- haj.gov.sa, mc.gov.sa, saudieng.sa (Saudi Council of Engineers): connection failure or HTTP error.
- balady.gov.sa: timeout.
- mot.gov.sa: answered, but the page was a "Site under maintenance" notice (217 chars). Do not register.
- `https://stats.gov.sa/ar/28` (Hajj bulletin page): HTTP error from the fetcher. A Hajj statistics page
  was found by search (`https://stats.gov.sa/ar/w/%D8%A5%D8%AD%D8%B5%D8%A7%D8%A1%D8%A7%D8%AA-%D8%A7%D9%84%D8%AD%D8%AC`)
  but it was not fetched here, so it is not in section A.

## D. Allowlist corrections found (code, `app/domain/source_suggestions.py`)

- `gastat.gov.sa`: the host does not resolve (no DNS record). GASTAT's real site is `stats.gov.sa`.
  It is already covered by the `gov.sa` rule, so the entry is dead, not harmful.
- `sce.org.sa`: the host does not resolve. The Saudi Council of Engineers site is `saudieng.sa`, which is
  NOT under `gov.sa` and is NOT on the list, so suggestions from it are rejected today. Adding it is an
  owner decision (it is a statutory body, not a `gov.sa` host).
- `momah.gov.sa`, `mc.gov.sa`, `mot.gov.sa`, `haj.gov.sa`, `sbc.gov.sa`, `rega.gov.sa`, `stats.gov.sa` all resolve and are covered by the wildcard.

## E. What this list needs before anything is registered

1. Owner go-ahead to register sources (production data write, and the sync then fetches these pages).
2. A decision on `saudieng.sa` (add to the allowlist or leave excluded) and removal of the two dead entries.
3. A decision on figures: ingest `.xlsx` / `.pdf` releases (needs a connector the app does not have for
   remote files; the `docx` and `text` kinds are manual uploads) or keep figures as `needs_source`.
4. A retest of section C from the deployment network.

No periodic sync, no activation, no paid service is involved in any step above.
