# Nashr Publisher: Phase 2 (owner go-ahead 2026-12-09)

Owner: «نبغاها وانطلق فيها بعد بشكل موازي». Phase 2a/2b, all migration-free, no paid
service, nothing persisted, nothing published.

- `app/domain/idea_engine.py`: topic decomposition (audience, engine, level) with a rule table of
  meaningful combinations (not a cross product). 8 of the 12 sub-engines: questions, risks,
  comparison, scenarios, decisions, gaps, problems, opportunities. Missing: events, connections,
  experiments, knowledge. Ranking prefers gaps when the bank covers the topic poorly, and keeps
  engine diversity. Each candidate carries the four engineer questions; every candidate has
  `needs_sources=true` and states no fact.
- `app/domain/series_engine.py`: central idea -> 4 branches (before decision, decision thinking,
  finding mistakes, case studies) -> episodes -> follow-up questions. Depth capped at 3.
- Both run every candidate through the phase 1 novelty check (bank plus already-kept items);
  DUPLICATE is dropped and counted.
- `POST /api/publisher/ideas/preview`, `POST /api/publisher/series/preview`: owner login,
  read-only (reads TEXT DRAFT/APPROVED corpus), return `persisted:false`.

Not in this slice (needs owner or research design): saving candidates as DRAFT artifacts,
source attachment from official sources, learning engine, any publishing path.
