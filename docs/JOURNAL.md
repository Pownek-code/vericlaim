# Journal

One line per decision or surprise. This feeds the limitations section of the report.

## Data quirks

- The synthetic pack reuses one repair estimate (`repair-estimate.txt`, left front panels,
  1850 EUR, dated 2026-11-18) for CLM-SYN-001, 003 and 004. For 004 (engine failure dated
  2026-11-28) the estimate is dated *before* the incident and describes body panels, so
  date and amount fraud signals fire there too, although `expected-results.json` expects a
  low fraud risk. The decision (decline under C-02) is unaffected: exclusion is checked
  before fraud.
- `RESULTS_EXPECTATIONS.md` expects CLM-SYN-003 to cite `C-04`; `expected-results.json`
  expects `C-01` and `C-04`. We cite both.
- The 4 synthetic claims have no declaration date, so the late-declaration signal can
  never be evaluated on them.
- Two claim formats exist: `synthetic-dataset/claims.json` (policy by id, attachment type
  from the extension, amount at top level) and `sample-claim/claim.json` (embedded policy
  without dates, typed attachments, amount inside the incident, no incident type).
- The sample images are SVG drawings whose `<title>`/`<desc>` describe the damage. The
  baseline image analyzer reads that accessibility text (confidence 0.6); it is not a
  vision model. A real model plugs in behind the same interface.

## Decisions

- Fact ids are deterministic (`ev-<source>-<subject>-<field>`), defined once in
  `schemas/catalogue.py`.
- `confidence` means "read correctly", not "true".
- The store is add-only: facts are frozen, the fact list is a tuple, `add()` re-validates.
- `fraud` and `consistency` start empty and are checked by `ensure_complete()` before a
  decision or an export, so the store can be filled stage by stage.
- Official plain-string lists (`fraud.signals`, `consistency.issues`) are kept; structured
  details live in declared extension fields, so exports still validate against the
  official JSON Schema.
- Fraud signals have three outcomes: fired, clean, not evaluable. A low score where
  less than half of the total signal weight could be checked is reported as `unknown`,
  not `low` (this is CLM-SYN-002, whose estimate is missing).
- `severity_mismatch` needs a graded photo. The SVG baseline cannot grade severity, so
  on CLM-SYN-003 it is not evaluable; the score is 0.795 (high) from the two date and
  amount signals alone.
- CLM-SYN-004: R2 declines stay automatic even when fraud signals fire. Those signals
  come from the shared estimate, not from the claim.
- Rules cite clause *topics*. The arbiter resolves them to the clause ids retrieval put
  in the store. If a needed clause was not retrieved, no automatic outcome is allowed:
  the claim goes to human review with `clause_not_retrieved:<topic>` in the trail.
- The decision's confidence is the lowest confidence among the facts it cites (clauses
  excluded: retrieval confidence measures ranking, not reading).
- Contract retrieval cuts the contract at every clause heading (one chunk per clause:
  the unit of retrieval is the unit of citation). Topic queries combine a fixed intent
  with the claim's incident type; on the 4 reference claims every topic retrieves the
  expected clause. For collision claims the exclusion topic returns C-01: the contract
  has no exclusion that applies to collisions.
- Retrieval robustness, Recall@1 on paraphrased questions (10 dev, 10 held-out, the
  held-out set written before any run and never used for tuning):
  BM25 0.4 / 0.3; BM25 + hand thesaurus 1.0 / 0.2 (overfits the dev questions);
  dense e5-small-v2 0.7 / 0.9; RRF(BM25, dense) 0.5 / 0.6 (k = 60 barely separates
  ranks 1 and 2, and no fusion weight chosen on dev helped). Default stays lexical
  (deterministic, no model in CI); dense is an opt-in extra; the thesaurus is opt-in.
- Perception writes exactly the hand-written fixture stores for the 4 reference claims
  (tested), so the reasoning tests on fixtures and the end-to-end run agree.
- The demo claim (`sample-claim/claim.json`) has no incident type and a policy without
  dates. The type is inferred from the description ("Choc lateral" -> collision,
  confidence 0.7, marked `inferred`). The missing policy period cannot be guessed, so
  the claim goes to human review (R3) instead of the organisers' illustrative
  "covered 1550 EUR". Deciding coverage without knowing the policy period would be a
  guess.
- An unreadable record (bad JSON, bad date, unknown format) is never dropped: it gets a
  store with an `invalid_input` run, a decision (R0, human review) and a letter.
- A stage that crashes or times out is retried once, then logged as `error`; its facts
  are absent and the arbiter treats them as missing evidence.
