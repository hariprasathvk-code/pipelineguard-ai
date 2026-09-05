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

- **Gemini** (`ai/prompts/gemini_prompts.py`): generates 4-section fix narratives (root cause, affected stages, exact fix, prevention), then self-scores its own output. `temperature=0` pinned; output still non-deterministic on `gemini-flash-lite-latest` (see Section 7). Live-verified.
- **Groq** (`ai/prompts/groq_prompts.py`): fault classification in ~0.3–0.6s warm (~1.3s cold first call — see Section 7). Model `qwen/qwen3.8-27b` via `GROQ_MODEL`. Live-verified: 9/9 calls returned valid JSON, no `<think>` leakage. Live-verified that `likely_compound` returns `True` on genuinely cascading inputs and `False` on isolated single-rule failures.
- **LangChain compound chain** (`ai/compound_chain.py`): correlates failed rules across stages into one failure chain, has Groq classify origin + compound-ness, then Gemini writes a single consolidated narrative. Live-verified against a real 8-failure cascade — correctly identified it as one root cause (a QA test file's metadata columns routed into Bronze), not 8 independent faults.
- **Ollama offline fallback** (`ai/prompts/ollama_prompts.py`, `ai/narrative_engine.py`): automatic fallback when Gemini fails. Live-verified end-to-end (forced a Gemini failure via `unittest.mock`, confirmed `narrative_engine` routed to Ollama and returned `source=='ollama'` with a 4-section narrative). Uses `llama3.2:1b`, ~62s per call, lower narrative quality than Gemini — fallback-only, see Section 7.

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
| Gemini model | `gemini-2.5-flash` | `gemini-flash-lite-latest` (configurable via `GEMINI_MODEL`) | `gemini-2.5-flash` is blocked for newly created API keys. `gemini-flash-latest` (its replacement) resolves to `gemini-3.8-flash`, whose free-tier quota is **per-project-per-model, 20 requests/day**, and that bucket is exhausted. `gemini-flash-lite-latest` has its own separate daily bucket. |
| Groq model | `llama-3.3-70b-versatile` | `qwen/qwen3.8-27b` (configurable via `GROQ_MODEL`) | `llama-3.3-70b-versatile` was decommissioned by Groq and now returns 404. `qwen/qwen3.8-27b` was verified live against the Groq models API and returns clean single-line JSON with no `<think>` preamble. Both `groq_prompts.py` and `compound_chain.py` read the same `GROQ_MODEL` var. |
| Groq classification latency | "<1 second" (proposal), "0.8s" (earlier draft of this doc) | ~0.3–0.6s warm; **~1.3–1.4s on a cold first call** | The sub-second figure holds for warmed calls in the bulk export. A cold first `classify_fault()` (client init + first TLS handshake) measured 1.359s — over the proposal's <1s target. Reported honestly rather than rounded down. |
| Ollama model | `llama3.1:8b` | `llama3.2:1b` | On this machine's CPU-only hardware (no GPU), the 8B model took 232s-600s+ per call — not viable as an "instant" demo failsafe. |
| Ollama latency | "30-75s" (earlier draft of this doc), "<5s" (mid-term submission Section 8) | **~62s measured** for a real single-narrative generation | Direct measurement this round: `generate_fix_narrative()` via `llama3.2:1b` took 62.5s. The "<5s" claim in the mid-term submission was optimistic and is corrected here. Ollama remains a *fallback-only* path (offline demo failsafe), not a latency-competitive one; its narrative quality is also visibly lower than Gemini's (it hallucinates table/column names not present in the input). |
| Gemini output determinism | Implied reproducible (self-eval "must score ≥4/5" per run) | **Non-deterministic even at `temperature=0`** | `gemini_prompts.py` now pins `temperature=0` (same as `groq_prompts.py`). Groq output is byte-identical across runs; Gemini's `gemini-flash-lite-latest` is **not** — 3 calls on identical input produced 3 different narratives, and across two back-to-back full exports 4 of 9 self-eval scores changed (one run had a `3`). Google does not guarantee determinism at `temperature=0` on this serving tier; `seed` does not fix the generation-side variance. See "Evidence-capture strategy" below. |

### Evidence-capture strategy (AI self-eval scores)

**Chosen: strategy (a) — single canonical run.** Because Gemini narrative output
is non-deterministic (see the deviations table) and the free-tier daily quota is
tight (repeated 429s), the official QA evidence is **one captured run**, recorded
with its timestamp and the exact per-row scores in
`dashboard/exports/ai_narratives.csv` plus `ai/narratives/narrative_log.jsonl`.
The run-to-run score variance is disclosed as a known limitation, not hidden.
We are *not* using best-of-N or mode-of-3 — it would triple quota usage for a
softer claim.

Canonical run captured: **2026-09-03** (after the rule-4 **and** rule-12 `details`
enrichment; `validation_summary.csv` blocks `schema_drift` @ `2026-09-03T10:52:04`
and `lineage_break` @ `2026-09-03T12:26:42` regenerated, all other run labels
unchanged from July). `GEMINI_MODEL=gemini-flash-lite-latest`,
`GROQ_MODEL=qwen/qwen3.8-27b`, `temperature=0` on both providers.

The evidence set is now **10 rows, not 9**: regenerating the `lineage_break`
block against today's clock added `lineage_break`/rule 12 (`freshness_check`) —
`fault_low_row_count.csv` contains an `order_date` of `2026-04-13`, now 143 days
old vs. the 120-day threshold (it was fresh when the block was first built in
July). This is a correct time-relative validation result, not a regression.

Per-row `narrative_source` / `self_eval_score` — all 10 rows `gemini`:

| run_label / rule | score |
|---|---|
| type_mismatch/3 | 5 |
| type_mismatch/6 | 5 |
| type_mismatch/8 | 4 |
| type_mismatch/11 | 4 |
| kaggle_real_data/9 | 5 |
| kaggle_real_data/12 | 4 |
| schema_drift/2 | 5 |
| schema_drift/4 | 4 |
| lineage_break/4 | 4 |
| lineage_break/12 | 4 |

Score list: `[5, 5, 4, 4, 5, 4, 5, 4, 4, 4]` — **10 of 10 ≥ 4/5** on this run.
(`schema_drift`/rule 4 has scored 3 on some adjacent runs — its "Exact fix"
section can read generic — so the ≥4/5-every-time claim still cannot be
guaranteed; see the run-to-run variance note above.) Re-running the export will
produce a *similar but not identical* distribution.

Hallucination check (all 10 narratives scanned for `s3` / `bucket` / `glob`):
**0 hits.** Before the enrichment, `schema_drift`/4 and `lineage_break`/4 both
invented `s3a://bucket/...` paths and glob patterns from the bare
`{'observed_value': N}` payload. Rule 12 got the same treatment: its `details`
now carry `days_ago`, `threshold_days`, `reference_date`, and a per-row
`direction` (`stale` / `future` / `unparseable`). Before, the `lineage_break`/12
narrative wrongly called `2026-04-13` a "future date"; it now correctly reads
*"data age of 143 days, which breached the maximum freshness threshold of 120
days … backfilled legacy data"*.

## 8. Remaining for Phase 1 close-out

- Power BI Desktop: build the 2 initial views (Schema Health, Error Trends) against `dashboard/exports/gold_sales.csv` and `dashboard/exports/validation_summary.csv`
- Kaggle dataset decision (swap or document as permanent deviation)
- Phase 1 demo rehearsal
- ~~Regenerate `validation_summary.csv` for `schema_drift` / `lineage_break` so the enriched rule-4 `details` flow through the bulk export path.~~ **Done** — both blocks regenerated 2026-09-03; rule 4 and rule 12 `details` now carry expected/actual/shortfall/source_path and days_ago/threshold_days/direction respectively. Narratives verified grounded (0 hallucination hits across all 10 rows).
- Minor test gap: `rule_12_freshness_check`'s new `direction` branch has no coverage for `"unparseable"` / `"future"` dates (only `"stale"` is exercised by `fault_dataset.csv`). `rules.py` dropped 100% → 98% for this reason.
