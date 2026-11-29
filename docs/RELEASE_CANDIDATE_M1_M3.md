# Release candidate notes: sources, knowledge bank, topic discovery (M1 to M3, dormant provider)

Status: candidate only. Not pushed, not merged, not deployed. Needs the owner's approval (see "Gates").
Base: origin/main 02e78a3b. Stack: commits D26..D49 on branch exec/m1-ui2 (head 6e48fd5f plus the docstring commit that follows it).

## What a deploy of this stack does on the live system
- `railway.toml` startCommand runs `python scripts/migrate.py` on every deploy. Deploying this stack therefore RUNS migrations 0090 and 0091 on the live database. A merge to the branch Railway deploys is a production publish AND a migration.
- Alembic: single head 0091_source_units, chain 0088 > 0089 > 0090 > 0091 (checked with `alembic heads`). The live database revision was NOT read; drift against 0089 is unverified.
- 0090 creates source_registrations, source_items. 0091 creates source_units, source_unit_relations. No existing table is altered or read. Rollback: `alembic downgrade 0089_nashr_agent_tasks` drops those four tables (and their indexes); source data entered after the release is lost on downgrade (no backup exists per the Railway notes).
- Tested on disposable PostgreSQL 14.25 (UTF8): upgrade to head, journeys with auth ON. Never run on the live DB.

## Environment (names only)
- NASHR_AUTH_PASSWORD (and NASHR_AUTH_USERNAME): with it unset the gate is OFF. New routes fail closed with 503 when it is unset (unless the test-only NASHR_SOURCE_INGEST_ALLOW_OPEN=1, which must NEVER be set in production; it is ignored when the app looks production-like).
- NASHR_SESSION_SECRET (optional key separation). Auth is one shared password and a stateless HMAC cookie (7 days, Secure, HttpOnly, SameSite=Lax). No rate limit on login. The live Origin used for the same-origin check on mutations was not confirmed.
- NASHR_SOURCE_SCHEDULER=1 turns the periodic sync on (default off, hook wired in app/main.py lifespan). NASHR_SOURCE_SYNC_MINUTES sets one global interval. Max 5 sources per tick, failure backoff, no per-source interval (would need a migration).
- Not production: HARNESS_FAKE_TOPIC_PROVIDER (test harness only).
- Discovery provider: none wired. get_provider() returns None, pinned by a test. Nothing leaves the app.

## Gates (owner's WhatsApp 2026-11-29 15:36:34, wamid.HBgMOTY2NTMyNzc3Njc4FQIAEhggQTVGNzRFNzFDQjQyQkQwRjZFOEM2MTM0ODRCMzE5N0MA)
1. No production publish before the earlier exposure is handled or a documented alternative is given and he approves.
2. No paid service or consumption cap overrun without explicit approval.
3. No migrations or sensitive production changes without prior approval. This stack contains two.
Open item for gate 1: root cause of the earlier exposure is undetermined (plan File: Railway logs show no deploy or variable change; restart-gap hypothesis unproven). The proposed alternative is the fail-closed 401 regression check on every release (an anonymous request to a protected endpoint must return 401) plus an alert if one returns 200.

## Known technical gaps (not claimed done)
Live DB encoding and revision unread. HTTPS browser login and a real phone viewport unproven. Real periodic sync over days unseen. Real provider response never seen. Contradiction heuristics only characterized on 16 synthetic pairs. No login rate limit. Single shared password.
