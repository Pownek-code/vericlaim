# Running VeriClaim

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                                   # install
uv run vericlaim run data/synthetic-dataset/claims.json   # the 4 reference claims
uv run vericlaim run data/sample-claim/claim.json          # the organisers' demo claim
uv run pytest -q -m "not slow"                            # tests (no model download)
```

Outputs go to `results/` (change with `--out`):

| Path | Content |
|---|---|
| `results/results.json` | one decision per claim, in the `RESULTS_EXPECTATIONS.md` format |
| `results/stores/<claim>.json` | the full EvidenceStore: facts, fraud, consistency, run log |
| `results/decisions/<claim>.json` | the full decision: rule trail, signals, citations, status trail |
| `results/letters/<claim>.txt` | the letter to the policyholder (French) |

Options: `--claim-id CLM-SYN-003` (repeatable), `--policies`, `--contract`,
`--retrieval lexical|dense|hybrid` (dense needs `uv sync --extra dense`), `--sequential`.
The same settings can come from `VERICLAIM_CONTRACT`, `VERICLAIM_POLICIES`,
`VERICLAIM_RETRIEVAL` and `VERICLAIM_QUERY_EXPANSION`.

## Evaluation

```bash
uv run vericlaim evaluate            # writes results/metrics.json, REPORT.md, example-decision.json
uv run vericlaim evaluate --no-ablation
```

The suite builds two splits and runs every case through the real pipeline, each in its
own folder (`claims.json`, `policies.json`, estimate, images), exactly like a user's file:

* `dev`: the 4 reference claims and their perturbations (used while building).
* `test`: the 6 held-out claims of `eval/test-cases.json` and their perturbations. They
  were written after the rules were frozen, by the same author: held-out, not blind.

Perturbations change one thing and say what must happen: drop or corrupt the estimate,
drop the photos, attach an `.exe`, break the JSON, move the incident outside the policy
period, date the estimate before the incident, inflate the declared amount, change the
type to mechanical failure, replace the photo with an undamaged one.

`results/REPORT.md` has accuracy per split, the route confusion matrix, robustness per
perturbation, fraud precision/recall at 0.30 and 0.60 with every false positive and
negative, citation existence and support rates, extraction exact match, latency per
stage, and an ablation without the image agent. It starts with what the numbers do
*not* show.

## Architecture in one picture

```
claims file ─► ClaimLoader (one adapter per format) ─► Claim
Claim ─► perception agents, in parallel (form, policy, document, image) ─► facts
facts ─► EvidenceStore ─► retrieval (clause per topic) ─► fraud ─► consistency
EvidenceStore ─► Arbiter (rule table R0–R6, blind) ─► Decision ─► LetterWriter
```

Layers only import downward: `schemas` ← `ingestion`, `agents` ← `retrieval`,
`analysis` ← `decision` ← `pipeline`. `pipeline/wiring.py` is the only module that knows
which concrete class implements each interface; pass a replacement by name to
`Container(...)` to swap one (tests do this to inject crashing agents or fake analyzers).
