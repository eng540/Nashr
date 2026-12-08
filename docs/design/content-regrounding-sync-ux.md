# Content re-grounding, sync connection, and review UX (design only, no deploy)

Status 2026-12-06. Base: origin/main 3fe2ebe5 (post #386). Nothing here calls an
external API, spends money, posts, migrates or changes production. Every
enablement step is owner-gated.

## Problem

The content bank holds 1,514 artifacts (live read 2026-12-04: 1,148 DRAFT,
365 APPROVED, 1 REJECTED). The accuracy audit flagged 23 items needs_source and
left 26 items marked unverified, and found APPROVED items whose figures have no
recorded source. Today there is no pipeline that re-grounds an artifact's
factual claims against an official source after the item exists.

The existing grounding check (`app/domain/claim_grounding.py`, see
`docs/operations/GROUNDING_CHECK.md`) grades extracted knowledge units against
their own PDF text at extraction time. It does not cover artifacts, and it does
not look at external sources.

Content rules that constrain this design: official sources only, never invent a
source, Saudi compliance before accuracy before design, no accreditation status
shown.

## 1. No-cost grounding and search design

"Search" here is not a web search provider. There is no paid search API and no
general web crawl. The only corpus is the text of official sources the owner
names, fetched through the existing source sync (RSS/web registrations,
`app/application/source_scheduler.py`; fetch is egress only, no AI call).

Flow, per artifact:

1. Claim candidates come from the artifact text. For v1 the audit already
   identified the load-bearing figures (SBC clause numbers, dimensions,
   percentages), so v1 needs no AI: the candidate list is the audited figure
   set plus any new numeric or clause-shaped claims matched by pattern. AI
   claim extraction is a separate, later, gated step (Gemini free tier, queued,
   rate limited; observed 429/503), never inline.
2. Match each candidate against the synced official source text with the same
   tiers the extraction-time check already uses: `exact` (normalised
   substring, also reversed), `skeleton` (spaces and alef/lam ligature damage
   ignored), `words` (85% of prefix-stripped words in one window). Reuse
   `SourceIndex` and the tier functions as a library; do not fork the logic.
3. Write the verdict onto the artifact's schemaless `metadata` JSON
   (`Artifact.metadata`, `app/domain/artifacts.py`), for example
   `metadata["grounding"] = {verdict, source_registration_id, quote,
   match_tier, checked_at, checker_version}`. Verdicts: `grounded`,
   `grounded_weak`, `unverifiable`, `unchecked`. Because `metadata` is
   schemaless, this needs no migration.
4. The checker only flags. It never edits content, never changes editorial
   status, never approves, never publishes. The API's current edit rules stand:
   DRAFT items accept PATCH, APPROVED items refuse it (409, observed on
   8aa754bc). For APPROVED items the verdict is report-only until the owner
   decides how to handle them.

Limits, honestly:

- Lexical matching cannot prove a claim true; it proves the figure or wording
  appears in the named official source. A false claim that quotes a real number
  out of context still needs the owner's eye.
- If the official source is a PDF with garbled embedded text (seen on a real
  Arabic book), items end `unchecked`, not dropped.
- A figure absent from the named sources is `unverifiable`, which is exactly
  the needs-source signal the review queue shows. No source is ever invented
  to fill the gap.

## Write gates (proved before any live apply or sync)

Two gates in `plan_regrounding` (`app/application/content_regrounding.py`) are
prerequisites for any live write run or periodic sync enablement. Both are
covered by unit tests and re-proved on the 2026-12-02 bank snapshot (613 DRAFT
items, sha256 866064a5...a85ea08):

1. Empty or failed source registry commits nothing. When no source text is
   usable, every DRAFT item plans `skip_no_sources` and the writer is never
   called. Snapshot proof: the same bank that planned 596 draft writes with
   zero sources before the gate now plans 613 skips, 0 writes.
2. Loss of sources preserves prior evidence. The payload records the source
   set it was checked against (ids plus a 16-char sha256 of each source text).
   With the registry empty, the whole plan is `skip_no_sources` (that is what
   the 613-item snapshot run does). With sources partly lost (current ids a
   strict subset of the stored ids), affected items plan `skip_preserve_stored`
   instead of a silent re-check on less coverage; `skip_preserve_stored` also
   blocks any `unchecked` (a non-result) from overwriting a stored verdict.
   With sources back, the run is idempotent (596 `skip_unchanged` on the
   snapshot). With the same or a grown source set, a real re-check proceeds and
   may write a downgrade to `ungrounded`; that is new evidence, not a breach.

## Validation on the 2026-12-02 bank snapshot

Offline run against the sha256-verified snapshot (613 DRAFT text items; the
snapshot predates the stat-pass flags, so live-only needs_source coverage is
not measurable offline):

- 596 of 613 items carry claim candidates; 17 are claim-free and skip. 6,321
  candidates, mean 10.3 per item, none hit the 50-item cap. 83% carry digits;
  marker-only candidates are 17% and on-topic for this bank.
- Audit-marker coverage: all 29 items carrying the audit's "[لم يتحقق]" marker
  yield candidates (408), and the marker sits on the same line as the flagged
  figure, so the flagged claim is the candidate. Nothing marked by the audit
  falls outside the extractor.
- Write gates and idempotency re-proved on the same data (see "Write gates").

## 2. Periodic sync connection design

`docs/operations/PERIODIC_SYNC_ENABLEMENT.md` describes the scheduler
(implemented on main, OFF in production, `NASHR_SOURCE_SCHEDULER` unset as of
the 2026-11-30 live read). Its step 4, connecting synced sources to grounding,
is what this section designs.

Prereqs at enablement time, all owner-gated:

- The owner names 1 to 3 official sources to register (for example the SBC
  publication pages or RSS feeds he points to).
- The live DB alembic revision is re-read first (it read 0089 on 2026-11-30;
  whether 0090/0091 have since run must be confirmed, not assumed).
- The write gates in `docs/design/content-regrounding-sync-ux.md` ("Write
  gates") are in place and their tests pass: an empty or failed registry must
  commit nothing, and loss of sources must preserve stored evidence.
- `NASHR_SOURCE_SCHEDULER=1` on the Railway service is a production config
  change and waits for the owner's word. Rollback: unset it.

Flow once enabled:

1. The runner syncs the registered official sources on the existing bounds
   (6-hour default interval, 15-minute floor, at most 5 fetches per tick,
   doubling backoff capped at 24 hours, one in-flight slot per registration,
   replica-local so one replica only).
2. Synced source text is the corpus for section 1's matcher. Re-grounding runs
   as a bounded batch (same bulk-write discipline already used on the content
   bank: external backup with sha256, re-fetch before each PATCH, byte-exact
   read-back, one item then batches, stop at first mismatch).
3. Extraction of synced items into knowledge units stays a separate, later,
   gated step and is not part of this design.

Not proven, carried over: no multi-day live run; only unit-level behaviour with
injected clock and fetch is tested.

## 3. Review UX design

Everything surfaces inside the existing content bank review
(`GenericArtifactReviewPanel.tsx`, `PostBankPage.tsx`, Arabic RTL). No new
navigation, no new authority.

- A grounding column and filter on the artifact list: `grounded` (shows the
  source name), `grounded_weak`, `unverifiable` (the needs-source queue),
  `unchecked`. The needs-source queue is a filter, not a new screen.
- A per-item evidence panel: the claim text, the matched source quote, the
  source name and URL, the match tier and the check date, copied from
  `metadata["grounding"]`. An item with no verdict shows "not checked yet",
  never an invented source.
- Owner actions stay exactly today's: edit DRAFT, approve, reject. No
  auto-approve, no auto-edit, no bulk edit of APPROVED. The 26 unverified
  items keep their marker until the owner resolves them.
- Nothing about accreditation status is shown anywhere, per the content rules.

## Out of scope

No auto-publish, no public posting, no deletion of any item, no paid provider,
no X API, no migration, no production config change, no change to review
state. Each of those stays behind its own owner gate.

## Open decisions for the owner (through main)

1. Which official sources to register for the first sync.
2. Whether to set `NASHR_SOURCE_SCHEDULER=1` (production config change).
3. How to handle grounding verdicts on APPROVED items, which the API refuses
   to patch today: report-only, or an owner-approved state change first.
