# VeriClaim — Pipeline Deep Dive

Each stage below follows the same structure: **Purpose → Input/Output → How it works → Failure modes → Concepts you learn → Tests**.
§13 walks one claim (CLM-SYN-003) through every stage from start to finish. Read it once you have read the rest.

---

## 0. The big picture

```mermaid
flowchart TD
    IN[Claim folder<br/>claim.json + attachments] --> V[1. Ingestion & validation]
    V -->|invalid_input| HR
    V --> O[2. Orchestrator<br/>deterministic state machine]
    O --> FA[4a. Form agent]
    O --> PA[4b. Policy agent]
    O --> DA[4c. Document agent]
    O --> IA[4d. Image agent]
    FA & PA & DA & IA --> ES[(3. EvidenceStore<br/>typed, validated)]
    ES --> RAG[5. Contract RAG]
    ES --> FR[6. Fraud aggregator]
    ES --> CA[7. Consistency auditor]
    RAG & FR & CA --> ES
    ES --> AR[8. Arbiter<br/>sees ONLY the store]
    AR --> CV{9. Citation validator}
    CV -->|invalid: regenerate ≤2x, then fallback| AR
    CV -->|valid| D[Decision JSON]
    D -->|route = automatic| L[10. Letter]
    D -->|human_review / fraud_review| HR[Human review queue]
```

There are two phases, separated by the EvidenceStore:

| | Perception (before the store) | Reasoning (after the store) |
|---|---|---|
| Reads | Raw files | Only the EvidenceStore |
| Nature | Probabilistic (models, OCR, vision) | Mostly deterministic (rules, scoring) |
| Errors | Bad input, low quality, extraction failure | Wrong logic, unsupported citations |
| Owner | Person A | Person B |

**Why this split matters.** If the decision is wrong, you can tell from the store alone whether
*perception* (the store contains a wrong fact) or *reasoning* (the facts are right, the conclusion is wrong) failed.
Without this boundary every bug is "the model did something weird".

---

## 1. Ingestion & validation

**Purpose:** make sure the claim is processable *before* spending any compute on it.

**Input:** a claim folder, or a `claims.json` entry plus attachment paths.
**Output:** a typed `Claim` object, or an `invalid_input` result listing its reasons.

**How it works**
1. Parse JSON into a Pydantic `Claim` model (required: `claim_id`, `policy_id`, `incident.date`, `incident.type`, `attachments`).
2. Check each attachment: does the file exist, is the extension supported (`.svg .png .jpg .pdf .txt`), is the size within limits, and does it actually open (sniff the first bytes, don't trust the extension).
3. Normalize: dates become ISO `date` objects, amounts become floats, and relative paths are resolved against the claim folder.
4. Semantic checks: incident date not in the future, declared date ≥ incident date, amount > 0.

**Failure modes → states**
| Situation | State | Pipeline continues? |
|---|---|---|
| Malformed JSON, missing `claim_id` | `invalid_input` | No: straight to human review with reasons |
| One attachment missing or unsupported | Record an issue, drop that attachment | **Yes**: the evidence agents will see it is missing |
| Future date | `invalid_input` issue | Yes, flagged |

> **Design principle: fail loudly, keep going.** Only reject the whole claim when nothing useful can be done with it.
> A missing photo is *information* (it triggers clause C-03), not a crash.

**Concepts:** schema validation, parse-don't-validate, defensive I/O, error taxonomies.
**Tests:** a malformed claim, an unsupported `.exe` attachment, a missing file, and a future date. Each must produce a structured error, not an exception.

---

## 2. Orchestrator (deterministic state machine)

**Purpose:** run the right agents in the right order, survive their failures, and **always reach a final state**.

```text
RECEIVED → VALIDATED → EXTRACTING → EVIDENCE_READY → REASONING → DECIDED → (LETTER_DRAFTED | ROUTED_TO_HUMAN)
     └──────────── any stage ────────────► FAILED_WITH_STATE (still produces a decision: human_review)
```

**How it works**
- A fixed graph in code: `[form, policy, document, image]` all run first (independent of each other, so they can run in parallel with `asyncio.gather` or a thread pool), then `[rag, fraud, consistency]`, then `arbiter`, then `letter`.
- Each agent call is wrapped with a **timeout**, a **retry policy** and **timing**:
  ```python
  for attempt in range(policy.max_retries + 1):
      try:
          result = with_timeout(agent.run, claim, files, seconds=policy.timeout)
          break
      except TransientError:      # rate limit, model server busy
          sleep(backoff(attempt)); continue
  ```
- **Three different failures get three different responses:**

  | Failure | Example | Response |
  |---|---|---|
  | Transient | LLM server timeout | Retry with backoff |
  | Bad input | Blurry image, empty PDF | **No retry**: `low_quality`, continue |
  | Bad output | LLM returns invalid JSON | Re-ask with the validation error (≤2), then `extraction_failed` |

- Every result (including failures) is appended to `store.agent_runs`, so the arbiter can see that "the image agent ran and failed", which is different from "there was no image".

**Why not let an LLM orchestrate?** An LLM deciding *which checks to run* can skip a check. For an insurance decision you
need to guarantee, and prove, that the coverage, evidence and fraud checks *always* run. Code gives that guarantee.
Write this up as ADR-0001. It is a classic presentation question.

**Concepts:** state machines, idempotency, retries with exponential backoff, timeouts, graceful degradation, concurrency.
**Tests:** inject a fake agent that raises, one that times out, and one that returns garbage. The pipeline must still produce a `Decision`.

---

## 3. The EvidenceStore

**Purpose:** the single, typed, auditable record of *everything the system believes about the claim, and why*.

**Evidence ID convention** (stable, deterministic, human-readable):
```
ev-<source>-<subject>-<field>[-<n>]
ev-form-incident-date        ev-form-incident-type       ev-form-declared-amount
ev-policy-period             ev-policy-coverage          ev-policy-deductible
ev-pdf-estimate-amount       ev-pdf-estimate-date        ev-pdf-estimate-zone
ev-image-left-side-damage    ev-image-front-bumper-clear
ev-clause-c-01               (a retrieved contract clause)
```
IDs are **deterministic** (no UUIDs), so re-running the pipeline produces the same IDs. That is what makes golden-file tests possible.

**Rules**
- **Append-only.** Agents add evidence; nobody edits another agent's evidence. Corrections are new evidence.
- **Provenance is mandatory**: `source_ref` points to the exact location (`claim.json#/incident/date`, `repair-estimate.txt#L6`).
- **`confidence` means "how sure am I that I *read* this correctly", not "is this true".**
  The form says the incident date is 2026-11-25 with confidence 1.0: we certainly read it correctly,
  but the policyholder may be lying. Truthfulness is the job of the fraud and consistency stages. Mixing these two notions is
  a common conceptual bug.
- The store is validated against `contracts/evidence-store.schema.json` **every time it is written to disk**.
  The official schema does not forbid extra fields, so we add `agent_runs`, `clauses`, `trace_id` and stay compatible.

**Concepts:** data provenance, immutability, schema contracts, the difference between extraction confidence and truth.

---

## 4. Specialist agents (perception)

### 4a. Form agent
Maps declared fields to evidence: incident date, type, description, declared amount, declaration date.
Deterministic, confidence 1.0. Also derives `declaration_delay_days`.

### 4b. Policy agent
Looks up `policy_id` in `policies.json` and writes `ev-policy-period`, `ev-policy-coverage`, `ev-policy-deductible`.
**Why an agent for this?** The arbiter must be blind to raw files, but it needs the deductible and coverage.
Everything the arbiter may use **must be in the store**. A missing policy gives `extraction_failed` and leads to human review.

### 4c. Document agent (repair estimate)
**Input:** `.txt` (and `.pdf` via `pypdf`).
**How it works, in layers:**
1. **Text extraction.** For PDFs: `pypdf`. If the text layer is empty, it is a scanned PDF: `low_quality` (OCR with Tesseract is a stretch goal).
2. **Rule-based extraction** of key fields with patterns: `Montant total TTC:\s*([\d\s.,]+)\s*EUR`, ISO dates, `Zone:`. A regex hit gets confidence ≈ 0.99.
3. **LLM fallback** (if enabled) only for fields the regex missed. Ask for JSON matching a Pydantic model, validate it, and if it is invalid, re-ask with the error. Confidence ≈ 0.7, and **always** check that the returned value literally appears in the source text (a cheap hallucination guard).
4. Partial success is allowed: amount found but date missing → write what you have and set status `extraction_failed` for the missing field.

**Concepts:** information extraction, rule-first/LLM-second cascades, structured outputs, grounding checks.

### 4d. Image agent (VehiDE)
**Input:** images (SVG is rasterized with `cairosvg`).
**How it works, in layers:**
1. **Quality gate:** resolution, and blur via variance of the Laplacian (`cv2.Laplacian(img, cv2.CV_64F).var() < threshold` means blurry). If it fails: `low_quality`, no further analysis.
2. **Baseline: CLIP zero-shot.** Score the image against prompts such as
   `"a photo of a car with a damaged left door"`, `"a photo of an undamaged car front bumper"`, …
   Softmax over the prompts gives the zone and a damaged/undamaged probability. No training, runs on CPU.
3. **Upgrade: YOLOv8n-seg fine-tuned on VehiDE.** Convert the VIA polygon annotations to YOLO format, train a few epochs on a
   free Kaggle/Colab GPU, then predict damage polygons plus class. Severity ≈ damaged area / car area.
   (VehiDE labels are not in English: inspect the annotation JSON and build a label map.)
4. Output one evidence per image: zone, damage yes/no, severity, confidence = model probability.

**Evaluate it on its own** on a VehiDE validation subset: damage/no-damage accuracy for CLIP, and mAP@50 for YOLO.
Report these numbers separately from the end-to-end metrics.

> **Honesty note:** the sample images are flat SVG drawings. Models trained on photos may misread them.
> Measure that, report it, and make sure **no decision depends on the image alone**. The image is
> corroborating evidence. This is a limitation reviewers will respect, not a weakness to hide.

**Concepts:** zero-shot classification, transfer learning/fine-tuning, annotation format conversion, mAP/IoU, data quality gates.

---

## 5. Contract RAG (retrieval-augmented generation)

**Purpose:** find *which contract clauses* apply, so every decision can cite actual contract text.

**How it works**
1. **Section-aware chunking.** Split `auto-policy-synthetic.md` on `## Clause` headings. One chunk = one clause,
   with its `clause_id` kept as metadata. *Never* split in the middle of a clause: legal meaning lives in the whole sentence,
   and negations ("is excluded", "does not prove") must stay with their subject.
2. **Query construction from evidence, not from raw text.** The reasoning side asks questions such as:
   `"is collision damage covered"`, `"exclusion mechanical failure without collision"`, `"deductible applied to repair amount"`,
   `"missing evidence of damage"`, `"contradiction between dates and estimate"`, built from the incident type and the flags raised.
3. **Hybrid retrieval.**
   - BM25 (lexical) matches exact terms: *"mechanical failure"*, *"deductible"*.
   - Dense embeddings (`bge-small-en-v1.5`) match paraphrases: *"engine broke down"* ↔ *"mechanical failure"*.
   - **Reciprocal Rank Fusion** merges the two rankings: `score(d) = Σ 1 / (60 + rank_i(d))`.
   - Optional cross-encoder reranker (`bge-reranker-v2-m3`) on the top-k.
4. Retrieved clauses are written to the store as `ev-clause-c-0x` (source_type `contract`), with the retrieval score as confidence.

**Retrieval vs. decision: an important design choice.** Dense embeddings handle negation badly (*"covered"* and
*"not covered"* end up as close vectors). So retrieval only **finds and quotes** the clause; the **rules** in the arbiter
decide what it means. The arbiter can only cite a clause that retrieval actually returned (§9, level 2),
so poor retrieval shows up as a measurable failure instead of a silent one.

**Evaluate it:** build about 20 queries with a gold clause each (paraphrases included) and report Recall@1, Recall@3 and MRR for
BM25 only, dense only and hybrid. With 5 clauses the task is easy. Say so, and explain that the pipeline is built for real
contracts (cross-references, amendments that override clauses).

**Concepts:** chunking strategy, sparse vs. dense retrieval, rank fusion, reranking, retrieval metrics, why RAG on legal text is hard.

---

## 6. Fraud aggregator

**Purpose:** a risk score with **named, cited, explainable** signals. It is a *triage* signal, never proof.

**Signals** (each is a pure function `store → Signal | None`, unit-testable on its own):

| Signal | Rule | Weight | Cites |
|---|---|---|---|
| `estimate_before_incident` | estimate date < incident date | 0.60 | `ev-pdf-estimate-date`, `ev-form-incident-date` |
| `amount_mismatch` | declared / estimate > 1.5 | 0.50 | `ev-form-declared-amount`, `ev-pdf-estimate-amount` |
| `declared_zone_not_damaged` | image shows no damage where the form says impact | 0.35 | `ev-image-*`, `ev-form-incident-description` |
| `severity_mismatch` | "major" declared, image severity moderate or less | 0.20 | … |
| `incident_near_policy_start` | < 30 days after `effective_from` | 0.20 | `ev-policy-period` |
| `late_declaration` | declared > 30 days after incident | 0.15 | … |
| `llm_narrative_flag` (optional) | LLM finds the narrative vague or inconsistent | ≤ 0.10 | `ev-form-incident-description` |

**Combining signals with noisy-OR:**
```
score = 1 − Π_i (1 − w_i · c_i)        c_i = min confidence of the evidence the signal relies on
```
Why noisy-OR rather than a sum? It stays in [0, 1], each extra signal *raises* the risk with diminishing returns,
and every contribution can be explained ("this signal added +0.30"). Cap the LLM weight low: weak, unverifiable signals must not decide anything on their own.

**Thresholds:** `< 0.30` low · `0.30–0.60` medium (human review) · `≥ 0.60` high (fraud review).
Tune them on the **dev** perturbation set only, then report precision/recall on the **test** set.

**Stretch goal:** train a gradient-boosting model on the Kaggle *Vehicle Insurance Claim Fraud* dataset (`FraudFound_P`) and add
its output as one more signal. Discuss the domain shift honestly: its features differ from ours.

**Concepts:** feature engineering, explainable scoring, probabilistic combination, threshold selection, precision/recall trade-off,
and the ethics of fraud flags (false positives harm honest customers, hence a human always stays in the loop).

---

## 7. Consistency auditor

**Purpose:** detect **conflicts between modalities** and summarize them as `consistent | ambiguous | inconsistent`.

Checks are pairwise between sources:
- form date ↔ estimate date ↔ policy period
- form amount ↔ estimate amount
- form description zone ↔ estimate zone ↔ image zone
- incident type ↔ kind of damage (an engine failure with a body-panel estimate is a conflict)

`inconsistent` = at least one hard conflict (a date or amount contradiction); `ambiguous` = soft conflicts or missing sources; `consistent` otherwise.
The fraud aggregator scores *risk*; the auditor describes *disagreement*. They overlap on purpose, and the arbiter uses both.

> **Data quirk to note in your JOURNAL:** the synthetic pack reuses the same repair estimate (left front panels) for every case,
> including CLM-SYN-004 (engine failure). Your auditor will rightly flag that. Decide, and document, how you handle it
> (§8 rule ordering makes 004 a decline before fraud matters).

**Concepts:** cross-modal verification, multi-source data fusion.

---

## 8. Arbiter (blind)

**Purpose:** make the decision **from the store alone**, as an ordered, auditable rule list.
An LLM may *phrase* the explanation; it never *makes* the decision.

**Ordered rules. Order is part of the logic:**

| # | Condition | Decision | Route | Clauses |
|---|---|---|---|---|
| R0 | Claim `invalid_input` | undetermined | human_review | – |
| R1 | Incident date outside policy period | not_covered | automatic* | C-01 |
| R2 | Incident type not covered / excluded | not_covered | automatic* | C-02 |
| R3 | Required evidence missing or unusable (no damage image, no estimate) | undetermined | human_review | C-03 |
| R4 | Fraud ≥ 0.60 **or** consistency `inconsistent` | undetermined | fraud_review | C-04, C-01 |
| R5 | Fraud medium, consistency `ambiguous`, or any key evidence confidence < 0.7 | undetermined | human_review | C-03/C-04 |
| R6 | Otherwise | covered, amount = estimate − deductible | automatic | C-01, C-05 |

\* upgraded to human review if fraud is high, so a decline never hides a fraud flag.

**Why this order?**
- **R2 before R3:** CLM-SYN-004 has no photo, but if the event is excluded anyway, missing evidence is irrelevant.
- **R3 before R4:** CLM-SYN-002 has a suspicious-looking image mismatch *and* missing evidence. Clause C-03 says
  *"Missing evidence does not prove fraud; it requires human review."* The contract itself tells us the order.
- **R6 uses the estimate amount, not the declared amount:** never pay out on the customer's own number when a document exists.

**Enforcing blindness, not just claiming it:**
1. Signature: `decide(store: EvidenceStore, contract_index: ContractIndex) -> Decision`. No paths, no `Claim` object.
2. An import rule (`import-linter`, or a simple test that inspects imports): `vericlaim.arbiter` must not import `agents`, `ingestion` or file I/O.
3. **The blindness test:** build the store, write it to JSON, copy only that JSON into an empty temporary folder,
   load it and call `decide`. You get the same decision with no raw files reachable.

**Optional LLM explanation:** give the LLM the decision, the fired rule and the cited evidence, ask for 3–4 sentences where
**every sentence ends with citations** like `[ev-pdf-estimate-amount, C-05]`, then pass the text to the validator (§9).

**Concepts:** policy engines, rule ordering as domain logic, separation of decision and explanation, information isolation.

---

## 9. Citation validator

**Purpose:** guarantee that **no decision cites something that doesn't exist or doesn't support it**.
The judges explicitly check this.

**Three levels:**
1. **Existence:** every `ev-*` id is in the store and every `C-0x` exists in the contract.
2. **Provenance:** every cited clause was *actually retrieved* for this claim (`ev-clause-c-0x` is in the store).
   This blocks an LLM from citing a clause "from memory".
3. **Support** (cheap and deterministic): every number or date mentioned in an explanation sentence must appear in the
   `attributes` of an evidence cited *in that sentence* (e.g. "1550 EUR" requires `ev-pdf-estimate-amount` + `ev-policy-deductible`).
   Optional upgrade: an NLI model checks that the evidence text entails the sentence.

**On failure:** regenerate with the validator's error message (≤ 2 attempts) → if it still fails, fall back to the
deterministic template explanation and add `citation_invalid` to `status_trail`. **Never let it pass silently.**
Count these events. "Regenerations per claim" is a metric.

**Concepts:** hallucination mitigation, grounded generation, validate-and-retry loops.

---

## 10. Letter writer

Templated, in French, filled only from `Decision` fields and cited evidence: covered (amount, deductible), not covered
(clause quoted), or under review (neutral wording, **never an accusation of fraud**). The LLM version is optional and passes through the same validator.

---

## 11. Evaluation harness

**Why it matters:** "Rigour of evaluation" is 15 points, and it is also the part that best shows you understand the system.

### 11.1 Datasets and splits
| Split | Content | Used for |
|---|---|---|
| `dev` | 4 reference cases + perturbations of them | Development, threshold tuning |
| `test` | Blind-authored cases (A writes ~5 for B, B writes ~5 for A) + their perturbations | **Final numbers only**, never used for tuning |
| `vision` | VehiDE validation subset (~300 images) | Image agent metrics |
| `retrieval` | ~20 queries with gold clauses | RAG metrics |

### 11.2 Perturbation operators (each one carries its expected label)
| Operator | Expected outcome |
|---|---|
| `drop_estimate` / `drop_image` | human_review, C-03 (unless already excluded) |
| `corrupt_document` (random bytes / empty) | extraction_failed → human_review |
| `unsupported_file` (`.exe`) | invalid_input issue |
| `malformed_json` | invalid_input |
| `shift_date_outside_policy` | not_covered, C-01 |
| `estimate_before_incident` | fraud_review, C-04 |
| `inflate_declared_amount ×3` | fraud_review, C-04 |
| `type_to_mechanical_failure` | not_covered, C-02 |
| `swap_image_to_undamaged` | human_review or fraud_review (signal `declared_zone_not_damaged`) |

Generate with a fixed seed (reproducible), and compose up to 2 operators per case.

### 11.3 Metrics (written to `results/metrics.json` → `results/REPORT.md`)
- **Decision:** accuracy, macro-F1 over decisions; per-route precision/recall; confusion matrix.
- **Abstention:** human/fraud review rate. Too high means the system is useless; too low means it is reckless.
- **Citations:** existence rate (**must be 100%**), support rate, regenerations per claim.
- **Fraud:** precision, recall, F1 at the chosen threshold; score histogram; 2–3 false positive and false negative examples, explained.
- **Extraction:** exact match per field (date, amount, zone) against perturbation ground truth.
- **Operations:** mean and **p95** latency per claim and per agent (p95 = the value 95% of runs stay under), failure rate per agent,
  estimated cost per claim (local LLM: compute seconds; if you use an API: tokens × price).
- **Degradation:** each metric with LLM off vs. on, and with the image agent off vs. on. This shows *what each component buys you*.

**Concepts:** test-set hygiene, synthetic data generation, label transfer, ablation studies, honest reporting.

---

## 12. Observability

- One `trace_id` per claim; each agent call is logged as a JSON line `{trace_id, agent, status, latency_ms, attempt, error}`.
- Langfuse via its SDK if the keys in `.env` are set; otherwise a no-op. The pipeline never depends on it.
- Latency metrics come straight from these logs: you get the operations section of the report for free.

---

## 13. Worked example: CLM-SYN-003 from start to finish

**Input:** collision on 2026-11-25, "major damage … alleged overnight incident", declared **9,800 EUR**, policy POL-SYN-AUTO-003
(collision, deductible 750, from 2026-06-01), attachments: left-side image + repair estimate.

**1–2. Ingestion → orchestrator:** valid; the 4 perception agents run.

**3–4. EvidenceStore after perception (excerpt):**
```json
[
 {"evidence_id":"ev-form-incident-date","source_type":"form","claim":"Declared incident date is 2026-11-25","confidence":1.0,"attributes":{"date":"2026-11-25"}},
 {"evidence_id":"ev-form-declared-amount","source_type":"form","claim":"Declared amount 9800 EUR","confidence":1.0,"attributes":{"amount_eur":9800}},
 {"evidence_id":"ev-policy-coverage","source_type":"contract","claim":"Policy covers collision_damage","confidence":1.0,"attributes":{"coverage":["collision_damage"]}},
 {"evidence_id":"ev-pdf-estimate-amount","source_type":"pdf","claim":"Estimate total 1850 EUR TTC","confidence":0.99,"attributes":{"amount_eur":1850}},
 {"evidence_id":"ev-pdf-estimate-date","source_type":"pdf","claim":"Estimate dated 2026-11-18","confidence":0.99,"attributes":{"date":"2026-11-18"}},
 {"evidence_id":"ev-image-left-side-damage","source_type":"image","claim":"Moderate damage on front-left door","confidence":0.9,"attributes":{"zone":"left_front_door","severity":"moderate"}}
]
```

**5. RAG** retrieves C-01 (collision), C-04 (contradictions), C-05 (deductible) → `ev-clause-c-01`, `ev-clause-c-04`, `ev-clause-c-05`.

**6. Fraud:**
- `estimate_before_incident`: 11-18 < 11-25 → 0.60 × 0.99 = 0.594
- `amount_mismatch`: 9800 / 1850 = 5.3 → 0.50 × 0.99 = 0.495
- `severity_mismatch`: "major" vs moderate → 0.20 × 0.9 = 0.18
- score = 1 − (1−0.594)(1−0.495)(1−0.18) = 1 − 0.406 × 0.505 × 0.82 ≈ **0.83 → high**

**7. Consistency:** `inconsistent`, with issues: date contradiction (estimate before incident) and amount contradiction (5.3×).

**8. Arbiter:** R0–R3 don't fire (valid, in period, covered type, evidence present). **R4 fires** → `undetermined`, `fraud_review`.

**9. Validator:** all cited ids exist; C-01 and C-04 were retrieved → valid.

**Output:**
```json
{
  "claim_id": "CLM-SYN-003",
  "decision": "undetermined",
  "route": "fraud_review",
  "fraud_score": 0.83,
  "fraud_signals": [
    {"name":"estimate_before_incident","contribution":0.594,"cites":["ev-pdf-estimate-date","ev-form-incident-date"]},
    {"name":"amount_mismatch","contribution":0.495,"cites":["ev-form-declared-amount","ev-pdf-estimate-amount"]},
    {"name":"severity_mismatch","contribution":0.18,"cites":["ev-form-incident-description","ev-image-left-side-damage"]}
  ],
  "eligible_amount_eur": null,
  "citations": ["ev-pdf-estimate-date","ev-form-incident-date","ev-form-declared-amount","ev-pdf-estimate-amount","C-01","C-04"],
  "confidence": 0.9,
  "needs_human_review": true,
  "explanation": "The repair estimate is dated before the declared incident [ev-pdf-estimate-date, ev-form-incident-date] and the declared amount is 5.3 times the estimate [ev-form-declared-amount, ev-pdf-estimate-amount]. Under clause C-04 these material contradictions require a fraud review; they are not, by themselves, proof of fraud [C-04].",
  "status_trail": ["ok", "needs_human_review"]
}
```

**10. Letter:** "under review" template, with neutral wording and no accusation.

### Expected results for the other reference cases
| Case | Rule fired | Decision / route | Key citations | Fraud |
|---|---|---|---|---|
| 001 | R6 | covered, automatic, **1850 − 300 = 1550 EUR** | C-01, C-05, `ev-pdf-estimate-amount`, `ev-policy-deductible` | low (~0.0) |
| 002 | R3 (no estimate; front image shows *no* damage despite "front impact") | undetermined, human_review | C-03 | reported, but labelled "unknown" because evidence is incomplete |
| 003 | R4 | undetermined, fraud_review | C-01, C-04 | high (~0.83) |
| 004 | R2 (mechanical_failure; policy only covers third-party liability) | not_covered, automatic | C-02 | low (estimate-zone conflict noted, see §7) |

---

## 14. Concept map (what you will be able to explain at the end)

| Domain | Concepts |
|---|---|
| Software architecture | Contract-first design, schema boundaries, deterministic orchestration, state machines, ADRs |
| Reliability | Error taxonomy, retries/backoff/timeouts, graceful degradation, idempotency |
| Data | Validation, provenance, append-only stores, extraction confidence vs. truth |
| NLP / RAG | Chunking, BM25, dense embeddings, RRF, reranking, retrieval metrics, negation pitfalls |
| LLM engineering | Structured output, validate-and-retry, grounding checks, LLM as explainer not decider, local models |
| Computer vision | Zero-shot CLIP, YOLO fine-tuning, annotation conversion, quality gates, mAP |
| ML / risk | Feature engineering, noisy-OR, thresholds, precision/recall, false-positive ethics |
| Evaluation | Dev/test hygiene, perturbation testing, ablations, latency p95, cost, honest limitations |
| Engineering practice | Git flow, PR review, CI, pre-commit, secret scanning, reproducibility |
