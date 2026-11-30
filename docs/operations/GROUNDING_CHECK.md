# Grounding check for extracted knowledge

Code: `app/domain/claim_grounding.py`, wired in `GeminiExtractor.extract_with_report` (`app/adapters/extraction/gemini.py`).

Each extracted idea is graded `grounded`, `ungrounded`, or `unverifiable` against the PDF text.
- Match tiers (weakest last): `exact` (normalised substring, also tried reversed), `skeleton` (ignores spaces, alef, lam: PDF ligature damage), `words` (85% of the quote's prefix-stripped words inside one source window of at most 2x the quote's word count, any order). Per-idea flag: `grounded_exact` for exact, `grounded_weak` for skeleton/words.
- The claim must share a word with the quote (Arabic prefixes al-, wa-, bi-, li- are stripped before comparing). Entities are checked only on cards (`check_card`), not on `ExtractedIdea`.
- Quotes under 12 characters, or missing quotes, are `unverifiable` and kept.
- Policy (`apply_policy`): flag, do not drop. Ungrounded ideas are dropped only when they are at most half of the batch and not all of it. Edge: exactly 50% (2 of 4) still drops them; strictly more than 50% (3 of 5), or all, keeps everything marked, because the check itself is suspect.
- Indexes are built per run (`SourceIndex`); no global cache holds whole sources.
- If under half the pages have text, or the PDF cannot be read, nothing is checked: every idea is marked `unchecked` and a warning is logged (`GROUNDING_UNCHECKED`). Every run logs `GROUNDING_REPORT`.
- Each returned idea carries `ExtractedIdea.grounding`. `extract_with_report` returns the report; `extract` returns the ideas as before.

Limits (real, measured):
- Lexical only: it cannot prove a claim true or catch a paraphrase that reuses source words.
- PDFs with garbled embedded text (seen on a real Arabic book) cannot be verified. They end as flagged, not dropped.
- Not persisted: the flag lives on the returned idea. Storing it on `knowledge_units` needs an additive migration, which is not included (user-gated).
- The pinned discovery prompts (Control Plane, migration 0045) ask the model to preserve "the original text when quoting" but do not require a verbatim copy of `original_text`. Before enabling the check on that path, publish a prompt version with the literal-copy rule and measure the rejection rate.
