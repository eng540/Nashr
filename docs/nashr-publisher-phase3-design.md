# Nashr Publisher: Phase 3 design (no-cost grounding, periodic sync, preview UX)

Status: **design only**. No implementation in this slice, no scheduler activation, no live
change. All owner gates stay exactly as they are: publishing per-operation approval, no paid
services, no migrations, no production-sensitive change without prior approval. Everything
below is migration-free (JSONB artifact metadata only) and reads existing infrastructure.

Context: phases 1-2 are live (#391-#395, main c409f480). The phase 2 doc lists as open:
"saving candidates as DRAFT artifacts, source attachment from official sources, learning
engine". This document designs the first two of those plus the owner-facing preview UX. The
2026-12-10 citation fix already put the attachment convention live on the bank
(`metadata.official_sources = [{name, url, verified_at}]`, `metadata.needs_source`,
`metadata.citation_fix_v1`); this design reuses that convention instead of inventing one.

## 1. No-cost grounding / search (source attachment)

Goal: every idea candidate and every factual claim in a draft gets either an official source
or an explicit `needs_source` flag. Nothing is invented; a claim without an official source
stays flagged, never silently cited.

What already exists and gets reused:

- **Source registry and connectors** (`app/api/source_registrations.py`,
  `app/application/source_connectors/`): rss, web, documents, drive, text, transcript.
  Registration and sync of URL sources is free and in-house: no paid API anywhere in this
  design.
- **Source items** (`app/api/source_items.py`, `source_sync_db`): synced items with stable
  external_ids, deduplicated.
- **Novelty/normalization** (`app/domain/novelty.py`): text normalization reused for
  matching, so candidate text and source text compare on the same footing.

Design:

1. **Official-source registrations.** A small curated set of official pages is registered as
   `web`/`rss` sources: GASTAT news and release pages (permits STS, real-estate price index,
   construction cost index, Hajj/Umrah statistics) and any other official body with a static
   page. Registration itself is data, not code; the initial list ships as a documented
   fixture the owner can edit.
2. **Candidate-to-source suggestion.** For each idea candidate or draft claim, match its
   keywords and figures against synced source items (normalized token overlap, same
   normalization as the novelty check). Output is a *ranked suggestion list* with
   `{name, url}` and the matched excerpt. Suggestions are shown to the owner/editor;
   attaching is a confirm action, not automatic.
3. **Attachment convention.** On confirm, the draft's metadata gains
   `official_sources: [{name, url, verified_at}]` (same shape as the citation fix) and
   `needs_source` is cleared for the covered claims. Claims still uncovered keep
   `needs_source: true` and the in-text marker «[تحتاج مصدرًا رسميًا]».
4. **Figure watch list.** A small in-repo table of the specific figures the bank relies on
   (permits counts, price/cost indices, Hajj/Umrah totals) with their official URLs and the
   value currently in use. The periodic sync (section 2) diffs newly synced source text
   against this table; a changed figure flags affected DRAFT artifacts with
   `metadata.stale_check = {figure, old, new, source_url, detected_at}`. APPROVED items are
   never edited; a stale APPROVED item is reported to the owner as a decision, exactly like
   the 8aa754bc route.

Explicit non-goals: no scraping of dynamic government forms (the SCE engineering-office
register cannot be verified automatically; such claims stay flagged), no promotion of
secondary sources to citations, no auto-approval, no paid search/grounding provider.

## 2. Periodic sync

Goal: official-source registrations refresh themselves so suggestions and the figure watch
stay current. Activation stays owner-gated; this section designs the flow only.

What already exists: `app/application/source_scheduler.py` is a complete default-off tick:
global 6h interval (min 15m via `NASHR_SOURCE_SYNC_MINUTES`), max 5 outbound fetches per
tick, exponential failure backoff capped at 24h, only active rss/web registrations, file
sources never fetched. Enabling requires `NASHR_SOURCE_SCHEDULER=1` in production, which is
a separate owner-approved change.

Design (no schema change):

1. **Tick** (unchanged from the existing module): select due registrations, fetch, parse,
   store new items, dedupe by external_id, record `last_sync_at` and failure count.
2. **Post-sync figure diff**: after each tick, run the figure watch diff (section 1.4) over
   items new in this tick. Flagging writes `metadata.stale_check` on DRAFT artifacts only,
   with the full metadata sent (the artifact PATCH replaces metadata wholesale — known API
   behavior).
3. **Observability**: per-tick counters (registrations due, fetched, new items, failures,
   figures flagged) logged; a repeated-failure registration surfaces in the owner preview
   page instead of silently backing off forever.
4. **Limits**: no per-source interval column (needs a migration; out of scope); one global
   interval with backoff is the design until the owner approves otherwise.

## 3. Owner preview UX

Goal: the owner can actually use the phase 2 engines without curl. Read-only against the
existing endpoints: `POST /api/publisher/ideas/preview` and
`POST /api/publisher/series/preview` (owner login, 401 unauthenticated, `persisted:false`).

Design:

- One owner-only page, no public route. Topic/audience/engine picker for ideas; central-idea
  and branch picker for series.
- Idea cards show: the candidate text, its engine, the four engineer questions, the novelty
  verdict (bank coverage, DUPLICATE dropped count), and, once grounding lands, the ranked
  source suggestions with their official URLs.
- Series view shows the branch -> episode -> follow-up tree with depth capped at 3, as the
  engine returns it.
- A "save as DRAFT" control is designed but **disabled** until the owner approves saving
  candidates as DRAFT artifacts (question already with the owner since 2026-12-09).
- Stale-figure flags (section 2.2) surface as a small banner list so the owner sees what a
  new official release invalidated.

## Sequencing

Each part ships independently, in this order:

1. Preview UX (read-only; immediate value, zero risk).
2. Grounding suggestions on registered official sources (read-only plus confirm-attach on
   DRAFTs).
3. Periodic sync activation (owner gate: `NASHR_SOURCE_SCHEDULER=1`, a production env
   change).

## Testing

- Unit: suggestion matching on injected source items; figure-diff flagging; watch-table
  parsing. Same pattern as the phase 2 HTTP tests (owner auth, no persistence).
- No live-fetch tests; connectors stay byte-injected as they are today.

## Risks

- Official pages change shape; the web connector degrades to flagged, never to a wrong
  citation.
- Figure watch is only as complete as its table; uncovered figures behave exactly as today
  (manual review, needs_source).
