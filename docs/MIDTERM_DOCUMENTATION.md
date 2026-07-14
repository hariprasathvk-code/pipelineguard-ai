# PipelineGuard AI — Midterm Documentation

**Impact pSiddhi 3.0 | S1-D-01 | Semester 1 — Data Track | pSiddhi-2026-01**
**Participant**: Hariprasath Krishnamoorthi (P493)
**Phase**: 1 (Weeks 4-9) — Foundation + Validation Engine + Initial QA

---

## 1. Summary

All Phase 1 code deliverables are complete and independently verified. Several
items originally scoped for Week 11 (Silver/Gold rules 6-12) and beyond were
completed ahead of schedule alongside the Week 5-9 work, since the rule
engine, AI layer, and orchestration were built together as one system rather
than staged strictly week-by-week.

| Deliverable | Proposal target | Actual |
|---|---|---|
| GE validation rules | First 5 (Bronze) by Week 9 | **All 12**, across Bronze/Silver/Gold |
| Unit tests | Rules 1-5 | **70** tests (unit + integration), all rules + AI layer |
| AI narrative + self-eval | 1 schema-mismatch scenario (Wk 6) | Working end-to-end, self-eval scoring 4-5/5 |
| LangChain + Groq compound detection | Wk 7 | Live-verified: correctly diagnosed an 8-failure cascade as 1 root cause |
| Power BI | 2 views (Wk 8) | **Not started** — data fully prepped, dashboard authoring pending |
| Airflow | DAG completing a full run (Wk 8) | Live-verified on both clean and fault-injected data |
| Coverage | — | **85%** (target in proposal: ≥80%) |

---

## 2. Architecture as built

```
Source CSV → Stage 1 Bronze (DuckDB) → Stage 2 Silver (DuckDB, join + calc)
    → Stage 3 Gold (DuckDB, CSV export) → Power BI [pending]
                    │
                    ▼
      Great Expectations (12 rules, 3 stage boundaries)
                    │
                    ▼
   LangChain compound chain → Groq (classify, <1s) → Gemini (narrative)
                    │                                        │
                    └──────────── Ollama (offline fallback) ─┘
                    │
                    ▼
              Apache Airflow (Docker + WSL2) — orchestrates all 3 stages
```

## 3. Validation engine — all 12 rules

| # | Rule | Stage | Mechanism |
|---|---|---|---|
| 1 | Null check | Bronze | Great Expectations (`ExpectColumnValuesToNotBeNull`) |
| 2 | Schema/column existence | Bronze | Great Expectations (`ExpectTableColumnsToMatchSet`) |
| 3 | Type validation | Bronze | Custom pandas coercion* |
| 4 | Row count threshold | Bronze | Great Expectations (`ExpectTableRowCountToBeBetween`) |
| 5 | Format check | Bronze | Great Expectations (`ExpectColumnValuesToMatchStrftimeFormat`) |
| 6 | Value range check | Silver | Great Expectations (`ExpectColumnValuesToBeBetween`) |
| 7 | Referential integrity | Silver | Great Expectations (`ExpectColumnValuesToBeInSet`) |
| 8 | Transformation correctness | Silver | Custom pandas comparison (with float tolerance)* |
| 9 | Duplicate detection | Silver | Great Expectations (`ExpectColumnValuesToBeUnique`) |
| 10 | Output schema match | Gold | Great Expectations (`ExpectTableColumnsToMatchSet`) |
| 11 | Completeness check | Gold | Great Expectations (`ExpectColumnValuesToNotBeNull`) |
| 12 | Data freshness check | Gold | Custom pandas datediff* |

\* Rules 3, 8, and 12 use direct pandas checks instead of a native GE
Expectation. Reason, discovered during implementation: a single bad value in
a CSV column collapses that column's *entire* inferred dtype to text, so a
dtype-based GE check flags every row instead of just the offending one (rule
3); transformation correctness needs a float tolerance a strict GE equality
check doesn't give cleanly (rule 8); and freshness is inherently relative to
"now," which doesn't map to a static GE expectation (rule 12). This matches
the proposal's own Risk #2 fallback: "custom Python DuckDB/pandas assertion
functions — same test coverage, simpler syntax."

Source: `validation/rules/rules.py`

## 4. QA evidence

- **Unit + integration tests**: 70 passing, 0 failing — `python -m pytest tests/unit tests/integration -v`
- **Coverage**: 85% (target ≥80%) — HTML report at `htmlcov/index.html`
- **Golden dataset** (50 clean rows): 0 false positives, confirmed via automated test (`TestRunGoldValidation::test_golden_dataset_has_zero_failures` and equivalents for Bronze/Silver) and via a live Airflow-orchestrated run
- **Fault dataset** (20 rows, 12 known faults): 10 of 10 applicable rules correctly detected via `fault_dataset.csv` (rules 4 and 10 are table-level and are proven via their own dedicated fixtures — `fault_low_row_count.csv`, `fault_gold_schema_mismatch.csv` — since a single CSV row can't embed a "wrong row count" or "wrong output schema" fault); verified both via pytest and via a live Airflow DAG trigger with `--conf`
- **HTML validation reports** (Data Docs equivalent, auto-generated per run): `validation/reports/pipeline_validation_report.html` — built via `python validation/build_html_report.py`
- **E2E tests** (live Gemini/Groq calls, not run by default to conserve quota): 6 tests in `tests/e2e/test_e2e.py`, covering the 3 canonical fault scenarios (schema drift, data type mismatch, lineage break) plus the golden/fault QA-suite assertions — all passing
- **AI self-evaluation**: narratives scored 4-5/5 in live testing (target: ≥4/5); log at `ai/narratives/narrative_log.jsonl`

## 5. AI layer status

- **Gemini** (`ai/prompts/gemini_prompts.py`): generates 4-section fix narratives (root cause, affected stages, exact fix, prevention), then self-scores its own output. Live-verified.
- **Groq** (`ai/prompts/groq_prompts.py`): fault classification in 0.8s, under the proposal's <1s target. Live-verified.
- **LangChain compound chain** (`ai/compound_chain.py`): correlates failed rules across stages into one failure chain, has Groq classify origin + compound-ness, then Gemini writes a single consolidated narrative. Live-verified against a real 8-failure cascade — correctly identified it as one root cause (a QA test file's metadata columns routed into Bronze), not 8 independent faults.
- **Ollama offline fallback** (`ai/prompts/ollama_prompts.py`, `ai/narrative_engine.py`): automatic fallback when Gemini fails. Live-verified end-to-end (forced a Gemini failure, confirmed correct routing to Ollama, got a valid narrative back). Uses `llama3.2:1b`, not the proposal's `llama3.1:8b` — see Section 7.

## 6. Orchestration status

Apache Airflow 3.3.0 running via Docker Compose inside WSL2 (custom image
extending `apache/airflow:3.3.0` with `duckdb`/`pandas`/`great-expectations`
baked in — see `Dockerfile`, `docker/airflow-requirements.txt`).

DAG `pipelineguard_bronze_silver_gold` (`pipeline/dags/pipeline_dag.py`)
sequences Bronze → Silver → Gold. Live-verified twice:
1. Clean data (`sales_data.csv`) — all 3 tasks succeeded, all 12 rules passed.
2. Fault-injection (`fault_dataset.csv`, triggered via `--conf`) — all 3 tasks
   succeeded (as tasks), and the validation reports correctly show 10 rule
   failures matching the dataset's known-fault design exactly.

## 7. Known deviations from the proposal

| Item | Proposal | Actual | Reason |
|---|---|---|---|
| Dataset | Real Kaggle retail/HR dataset | Synthetic, reproducible (`data/generate_datasets.py`, seed=42) | Decision still open — functionally equivalent for pipeline dev/testing |
| Gemini model | `gemini-2.5-flash` | `gemini-flash-latest` | The pinned model ID is blocked for newly created API keys; the alias resolves to Google's current default Flash model |
| Ollama model | `llama3.1:8b` | `llama3.2:1b` | On this machine's CPU-only hardware (no GPU), the 8B model took 232s-600s+ per call — not viable as an "instant" demo failsafe. The 1B model responds in 30-75s. |

## 8. Remaining for Phase 1 close-out

- Power BI Desktop: build the 2 initial views (Schema Health, Error Trends) against `dashboard/exports/gold_sales.csv` and `dashboard/exports/validation_summary.csv`
- Kaggle dataset decision (swap or document as permanent deviation)
- Phase 1 demo rehearsal
