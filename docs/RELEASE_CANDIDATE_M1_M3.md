# Release candidate notes: sources, knowledge bank, topic discovery (M1 to M3, dormant provider)

Status: candidate only. Not pushed, not merged, not deployed. Needs the owner's approval (see "Gates").
Base: origin/main 02e78a3b. Stack: commits D9..D51 on branch exec/m1-ui2 (head e2783c83).

## What a deploy of this stack does on the live system
- `railway.toml` startCommand runs `python scripts/migrate.py` on every deploy. Deploying this stack therefore RUNS migrations 0090 and 0091 on the live database. A merge to the branch Railway deploys is a production publish AND a migration.
- Alembic: single head 0091_source_units, chain 0088 > 0089 > 0090 > 0091 (checked with `alembic heads`). The live revision id was read as 0089 (see the live preflight section); no schema comparison was done.
- 0090 creates source_registrations, source_items. 0091 creates source_units, source_unit_relations. No existing table is altered or read. Rollback: `alembic downgrade 0089_nashr_agent_tasks` drops those four tables (and their indexes); source data entered after the release is lost on downgrade (no backup exists per the Railway notes).
- Tested on disposable PostgreSQL 14.25 (UTF8): upgrade to head, journeys with auth ON. Never run on the live DB.

## Rollback route (verified on a disposable PG 14.25, never the live DB)
The migrations are additive only (4 new tables). So the safe rollback is NOT a downgrade: redeploy the previous build and leave 0091 in place.
- Backward compatibility: the previous build (origin/main 02e78a3b) booted against a database at 0091: /health 200, anonymous /console 401, no startup errors.
- Backup and restore: `pg_dump -Fc` at 0089 and at 0091 (with one row in source_registrations). The 0091 dump restored into a fresh database with the row intact; the 0089 dump restored into a fresh database and `alembic upgrade head` with the new code reached 0091.
- Downgrade (only if the tables must go): `alembic downgrade 0089_nashr_agent_tasks` gave a schema identical to the 0089 dump (the only diff was pg_dump's random restrict token). It deletes the data in the 4 tables, so take `pg_dump -Fc` first.
- Before any live release: take a pg_dump of the live DB and restore it into a scratch database to prove it restores (not done: needs the Railway read route, same gap as the encoding read).

## Exposure guard and login limiter (candidate, not deployed)
- scripts/check_auth_guard.py BASE_URL: anonymous GETs to 7 protected API paths must each answer exactly 401 (a manual or scheduled check of API paths only, not HTML page behavior) and /health 200; anything else (200, 3xx, 403, 5xx, timeout, DNS error) is a failure with exit 1. Tested against the real app with the gate on (pass) and off (fail), and with wrong status and unreachable paths.
- Alert design (not enabled): run it after every deploy as a release step, and on a schedule (for example every 15 minutes) from a place outside Railway; a non-zero exit is the alert. The scheduled monitor needs the owner's approval of its scope, per the plan.
- Login limiter (app/api/auth.py): 5 failures per client in 10 minutes and 30 globally, then 429 with Retry-After, even for the right password. In memory, reset on restart, so with several replicas the limit is per replica. The per-client limit is trivially bypassed by spoofing the first X-Forwarded-For hop, so the real brake is the global cap of 30 failures per 10 minutes (about 4,300 guesses a day). Tradeoff: once the global cap is hit, even the owner's right password gets 429 for up to 10 minutes, so an attacker can lock the owner out. This is a modest brake, not a fix of the open auth gap, and not an adequate exposure alternative on its own. Also fixed: a password with non-ASCII characters used to raise an error in the credential comparison (an Arabic guess gave a server error).

## Environment (names only)
- NASHR_AUTH_PASSWORD (and NASHR_AUTH_USERNAME): with it unset the gate is OFF. New routes fail closed with 503 when it is unset (unless the test-only NASHR_SOURCE_INGEST_ALLOW_OPEN=1, which must NEVER be set in production; it is ignored when the app looks production-like).
- NASHR_SESSION_SECRET (optional key separation). Auth is one shared password and a stateless HMAC cookie (7 days, Secure, HttpOnly, SameSite=Lax). Login has the limiter described above (partial). The live Origin used for the same-origin check on mutations was not confirmed.
- NASHR_SOURCE_SCHEDULER=1 turns the periodic sync on (default off, hook wired in app/main.py lifespan). NASHR_SOURCE_SYNC_MINUTES sets one global interval. Max 5 sources per tick, failure backoff, no per-source interval (would need a migration).
- Not production: HARNESS_FAKE_TOPIC_PROVIDER (test harness only).
- Discovery provider: none wired. get_provider() returns None, pinned by a test. Nothing leaves the app.

## Gates (owner's WhatsApp 2026-11-29 15:36:34, wamid.HBgMOTY2NTMyNzc3Njc4FQIAEhggQTVGNzRFNzFDQjQyQkQwRjZFOEM2MTM0ODRCMzE5N0MA)
1. No production publish before the earlier exposure is handled or a documented alternative is given and he approves.
2. No paid service or consumption cap overrun without explicit approval.
3. No migrations or sensitive production changes without prior approval. This stack contains two.
Open item for gate 1: root cause of the earlier exposure is undetermined (plan File: Railway logs show no deploy or variable change; restart-gap hypothesis unproven). The proposed alternative is the fail-closed 401 regression check on every release (an anonymous request to a protected endpoint must return 401) plus an alert if one returns 200.

## Live preflight facts (author's read-only observation in the Railway UI, 2026-11-30)
- Live DB alembic revision reads 0089_nashr_agent_tasks (only the revision id was compared; no schema comparison against the 0089 chain was done). Encoding UTF8 (en_US.utf8). PostgreSQL 18.6. The four new tables do not exist live. Row counts are estimates from Railway's stats view (for example artifacts 1315, sources 1219, posts 97, publications 48).
- Railway shows no backups for the live database; automatic backups need the paid Pro plan. A live dump-restore has NOT been proven (the connection secret was not moved through any transcript).
- Migration, dump and restore, and downgrade were re-run on a disposable PostgreSQL 18.6 (UTF8): upgrade 0089 to 0091 creates the 4 tables; dumps at 0089 and 0091 restore; a restored 0089 dump upgrades to 0091; downgrade to 0089 works. Old-build-boots-on-0091 was proven on PG 14 only.
- Nashr service: source eng540/Nashr, branch main, AUTO DEPLOY ON PUSH, Wait for CI off. So a push to main deploys and runs migrations 0090 and 0091 on the live database via the start command.
- Live origin https://nashr-production-a4f21d88.up.railway.app. NASHR_AUTH_PASSWORD is set; NASHR_SESSION_SECRET and NASHR_SOURCE_SCHEDULER are not set (scheduler stays off). A stray variable named GEMINI_API_KE exists (left untouched).
- Release-day step: take a pg_dump -Fc with a PG 18 client from a place that can hold the connection secret and restore it to a scratch database before deploying.

## Known technical gaps (not claimed done)
Live DB revision id and encoding were read once by the author (see the live preflight section); a live schema comparison and a live backup-restore were not done. HTTPS browser login and a real phone viewport unproven. Real periodic sync over days unseen. Real provider response never seen. Contradiction heuristics only characterized on 16 synthetic pairs. Login limiter is partial (spoofable per client, replica-local, owner lockout possible). Single shared password.
