# Periodic source sync: what exists, bounds, and the enablement plan

Status: implemented and OFF in production. Enabling is a separate, user-gated step.
Code: `app/application/source_scheduler.py`, `app/application/source_sync_db.py`.

## What runs when enabled (`NASHR_SOURCE_SCHEDULER=1`)
- A background runner (`SourceSyncRunner`, started from the app lifespan) ticks and syncs due RSS and web registrations only (`URL_KINDS`).
- Interval: `NASHR_SOURCE_SYNC_MINUTES`, default 6 hours, never below 15 minutes.
- Failures back off: wait doubles per consecutive failure, capped at 24 hours.
- At most 5 fetches per tick. Never-synced sources go first, then oldest due.
- One in-flight slot per registration. A cancelled tick keeps the slot until its fetch worker ends.
- Replica-local: two replicas would each run a runner, so run one replica or add a lease before scaling.

## Cost
- RSS/web fetch makes no AI call and costs nothing beyond egress. AI extraction is a separate step and is not triggered by the sync.
- Gemini free tier is rate limited (observed 429 and 503), so extraction of synced items must be queued, not inline.

## Enablement plan (needs the user's go)
0. Prerequisite: the content re-grounding write gates in
   `docs/design/content-regrounding-sync-ux.md` are merged and green: an empty
   or failed source registry commits nothing, and loss of sources preserves
   stored verdicts. No sync feeding re-grounding without them.
1. Pick a conservative interval (6 hours) and register 1 to 3 RSS sources the user names.
2. Set `NASHR_SOURCE_SCHEDULER=1` on the Railway service (redeploy). Rollback: unset it.
3. Measure after 24 hours: runs, new items per run, failure count and backoff per source, duplicate rate (must be 0), time per tick.
4. Only then connect extraction with the grounding check (`app/domain/claim_grounding.py`).

## Not proven
- No multi-day live run has happened. Only unit-level behaviour with injected clock and fetch is tested.
