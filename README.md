# VeriClaim

Traceable triage and arbitration of auto insurance claims.

VeriClaim reads a claim (form, repair estimate, photos, policy), writes every fact it
finds into a typed **EvidenceStore**, retrieves the contract clauses that apply, scores
fraud risk from explainable signals, and decides: **covered**, **not covered**, or
**send to a human**. Every decision cites the facts and clauses it rests on, and those
citations are checked automatically.

```
claim folder ──► perception ──► EvidenceStore ──► clause retrieval ──► fraud + consistency ──► arbiter ──► decision + letter
                (form, policy,   (facts only,      (BM25 over the        (noisy-OR score,       (rule table,
                 estimate,        typed, add-only)   contract clauses)     hard/soft issues)      sees only the store)
                 photos)
```

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run vericlaim run data/synthetic-dataset/claims.json   # decide the 4 reference claims
uv run vericlaim evaluate                                 # evaluation report in results/
uv run pytest -q -m "not slow"
```

## Design

- **Layered and decoupled.** Schemas → perception agents → retrieval and analysis →
  decision → pipeline → evaluation. Each layer depends only on the ones below it, through
  small interfaces (abstract base classes); a wiring `Container` builds the components
  and lets any of them be swapped (tests replace agents and analyzers this way).
- **The EvidenceStore is the contract** between reading files and reasoning about them.
  Fact ids are fixed names, facts are frozen once written, and `confidence` means "read
  correctly", never "true".
- **A blind arbiter.** The decision stage never opens a raw file; a test scans its
  imports to make sure. Rules are a first-match table (R0–R6), each citing contract
  clause topics.
- **Citations are verified** at three levels: the cited fact exists, the cited clause
  was actually retrieved, and every number or date in the explanation comes from the
  cited facts. A failing explanation is regenerated, then replaced by a template.
- **Failure is a state, not a crash.** Missing files, unreadable documents, invalid
  input and agent timeouts are recorded in the run log and lead to human review.

## Results

On 95 evaluation cases (4 reference claims, 6 held-out claims, and one-change
perturbations of each), see [`results/REPORT.md`](results/REPORT.md):

| Metric | Value |
|---|---|
| Decision + route + required clauses | 100% |
| Citations that exist and were retrieved | 100% |
| Explanations supported by the cited facts | 100% |
| Fraud precision / recall at 0.30 | 0.93 / 0.87 |
| Latency per claim | ~2 ms, no LLM calls |

The labels are hand-derived from the contract and the held-out claims were written by
the same team, so these numbers show agreement with our reading of the contract, not
accuracy on real claims. The report starts with these caveats.

## Documentation

- [`docs/RUNNING.md`](docs/RUNNING.md): commands, options and outputs.
- [`docs/PIPELINE.md`](docs/PIPELINE.md): every stage in depth, with a worked example.
- [`docs/JOURNAL.md`](docs/JOURNAL.md): design decisions and why they were made.

## Working on it

`main` is protected: every change goes through a branch and a reviewed pull request, and
CI (ruff and pytest) must pass.

## Data

All data in `data/` and the EvidenceStore schema in `contracts/` are **synthetic** and
come from the public starter kit of the HackShield Graduate Hackathon 2026 (Data & AI
challenge), where this project started. No real personal data is used.

## Authors

[Pownek-code](https://github.com/Pownek-code) and
[Korkech-Oussama](https://github.com/Korkech-Oussama).
