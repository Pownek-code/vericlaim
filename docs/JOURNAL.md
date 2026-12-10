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
