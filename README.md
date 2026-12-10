# VeriClaim

Traceable triage and arbitration of auto insurance claims.

VeriClaim reads a claim (form, repair estimate, photos, policy), writes every fact it
finds into a typed **EvidenceStore**, retrieves the contract clauses that apply, scores
fraud risk from explainable signals, and decides: **covered**, **not covered**, or
**send to a human**. Every decision must cite the facts and clauses it rests on.

```
claim folder ──► perception ──► EvidenceStore ──► clause retrieval ──► fraud + consistency ──► arbiter ──► decision + letter
```

## Status

Being rebuilt from scratch. A first prototype was written during the HackShield
Graduate Hackathon 2026; its code was removed and is still readable in the git history.

## What is here

| Path | Content |
|---|---|
| [`docs/PIPELINE.md`](docs/PIPELINE.md) | The design: every stage in depth, failure modes, a worked example |
| [`docs/JOURNAL.md`](docs/JOURNAL.md) | Decisions and surprises from the first prototype |
| [`contracts/evidence-store.schema.json`](contracts/evidence-store.schema.json) | The EvidenceStore JSON schema |
| [`data/synthetic-dataset/`](data/synthetic-dataset/) | 4 reference claims, policies, the contract, expected results |
| [`data/sample-claim/`](data/sample-claim/) | One complete claim folder with photos and an estimate |
| [`eval/test-cases.json`](eval/test-cases.json) | 6 held-out claims with hand-written expected outcomes |

## Working on it

`main` is protected: every change goes through a branch and a reviewed pull request.

## Data

All data in `data/` and the schema in `contracts/` are **synthetic** and come from the
public starter kit of the HackShield Graduate Hackathon 2026 (Data & AI challenge). No
real personal data is used.

## Authors

[Pownek-code](https://github.com/Pownek-code) and
[Korkech-Oussama](https://github.com/Korkech-Oussama).
