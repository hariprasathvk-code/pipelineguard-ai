# PipelineGuard AI
### AI-Powered Data Pipeline Validation Framework
**Impact pSiddhi 3.0 | S1-D-01 | Semester 1 — Data Track**

## Project Overview
PipelineGuard AI is an end-to-end AI-powered data pipeline 
validation framework that embeds intelligent quality checks 
across a Databricks-style Bronze-Silver-Gold lakehouse pipeline.

## Architecture
Source → Airflow DAG → DuckDB (Bronze/Silver/Gold) 
→ Great Expectations (12 rules) → LangChain 
→ Groq (fault classification) + Gemini (fix narrative) 
→ Power BI Dashboard

## Setup
1. Clone this repo
2. Create .env file with API keys (GEMINI_API_KEY, GROQ_API_KEY)
3. pip install -r requirements.txt
4. Generate the datasets: python data/generate_datasets.py
5. Run the pipeline stage by stage:
   - python pipeline/stages/stage1_ingest.py   (Bronze)
   - python pipeline/stages/stage2_transform.py (Silver)
   - python pipeline/stages/stage3_serve.py     (Gold, exports Power BI CSV)
6. Run tests:
   - python -m pytest tests/unit tests/integration -v   (fast, no live API calls)
   - python -m pytest tests/e2e -v                       (live Gemini/Groq calls, real quota)
7. Airflow orchestration (runs inside WSL2 + Docker Engine -- Airflow doesn't
   run natively on Windows; do NOT `pip install apache-airflow` into the
   Windows environment):
   - From WSL2, in the project root: `docker compose up -d` (first run builds
     a custom image with duckdb/pandas/great-expectations baked in -- see
     Dockerfile and docker/airflow-requirements.txt)
   - Wait for all 7 containers to report `healthy` before triggering anything:
     `docker compose ps`. Triggering immediately after `up` can hit a
     worker-to-apiserver timeout on the very first task (Airflow 3.x's task
     execution API isn't warmed up yet) -- it'll auto-retry and succeed on
     attempt 2, but waiting ~30-60s avoids it.
   - UI at http://localhost:8080 (user/pass: airflow/airflow)
   - Trigger manually: `docker compose exec airflow-apiserver airflow dags
     trigger pipelineguard_bronze_silver_gold`
   - Trigger a fault-injection scenario: add `--conf
     '{"source_csv": "/opt/airflow/project/data/tests/fault_dataset.csv"}'`
     (paths in conf must be absolute container paths, not relative to repo root)

## Tech Stack
- Python 3.10
- DuckDB 1.4.3
- Great Expectations 1.18.2
- LangChain 1.3.11
- Gemini 2.5 Flash (Google AI Studio)
- Groq Llama 3.3 70B
- Ollama Llama 3.2 1B (offline fallback -- see deviations below)
- Power BI Desktop

## Known Deviations from the Proposal
- **Dataset**: the default pipeline data is synthetic and reproducible
  (`data/generate_datasets.py`, seed=42) rather than sourced from Kaggle at
  the start. A real Kaggle retail dataset (Superstore Sales) is now also
  available as a drop-in alternative via `data/kaggle_adapter.py` -- see
  "Optional: real Kaggle dataset" in `data/DATA_DICTIONARY.md`. Both can be
  used side by side; the QA anchor fixtures (`data/tests/`) stay synthetic
  regardless, since they need exact, labeled faults real data can't provide.
- **Gemini model**: uses `gemini-flash-latest` instead of the proposal's pinned
  `gemini-2.5-flash` -- that exact model ID is blocked for newly created API
  keys ("no longer available to new users"). The alias resolves to Google's
  current default Flash model.
- **Ollama model**: uses `llama3.2:1b` instead of the proposal's `llama3.1:8b`.
  On this machine's CPU-only hardware (no GPU), the 8B model took 232s-600s+
  per call -- not viable as an "instant" live-demo failsafe. The 1B model
  responds in 30-75s, a real speed/quality tradeoff but the only one that
  actually meets the "zero visible degradation" demo goal.


  # D-08 Demo Rehearsal — 2026-09-06

3 complete run-throughs: clean run + 3 fault scenarios + live pytest.
Environment: Windows Python 3.10; Airflow 3.3.0 on LocalExecutor (Docker/WSL2).

## Results
- Clean run (golden_dataset.csv): 12/12 GE rules pass — all 3 runs
- Fault detection: 8/8 expected rule failures — all 3 runs
  (schema_drift: R2,R4 | type_mismatch: R3,R6,R8,R11 | lineage_break: R4,R12)
- pytest unit+integration: 95 passed, 1 warning — all 3 runs
- Coverage: rules.py 100%, ai_input.py 100%; project 68% raw / ~93% excl. demo scripts
- e2e (live Gemini/Groq): 6/6 passed — all 3 runs
- Airflow: clean + fault DAG runs both Success, 3 tasks green

## Known variance (disclosed)
AI self-eval scores are non-deterministic (Gemini, temp=0):
run1 [5,2,3,4,5,5,4,5] | run2 [5,4,5,5,4,4,5,4] | run3 [5,3,5,5,5,5,5,3]
Rule 4 (row_count) and Rule 12 (freshness) swing 2–5. The "every narrative ≥4/5"
target is not reliably met for table-level rules — see MIDTERM_DOCUMENTATION §7.

run1/, run2/, run3/ = raw terminal logs per step (source for submission screenshots).



## Participant
- Name: Hariprasath Krishnamoorthi
- ID: P493
- Program: Impact pSiddhi 3.0 — pSiddhi-2026-01