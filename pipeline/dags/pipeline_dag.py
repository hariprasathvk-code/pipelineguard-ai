"""Airflow DAG: sequences Bronze -> Silver -> Gold, matching the
proposal's 3-stage medallion pipeline.

Runs inside the WSL2 + Docker Engine Airflow instance described in the
README. The stage functions it calls (stage1/2/3 run()) are independently
tested via tests/integration and tests/e2e.

The container mounts the whole project at PROJECT_ROOT (see
docker-compose.yaml's PROJECT_ROOT env var + volume mount) rather than
relying on this file's on-disk position, since Airflow's DAGS_FOLDER
mount doesn't preserve the repo's directory nesting. Falls back to the
__file__-relative computation so this still works if run outside Docker
(e.g. `python pipeline/dags/pipeline_dag.py` for a quick syntax check).

pipeline.stages / great_expectations imports are deferred to inside each
task function, not done at module level -- Airflow's DAG processor
re-parses every DAG file on every scan cycle, and great_expectations
alone takes 10-30s+ to import, which blew past the default 30s
DagBag import timeout when it sat at the top of this file.

Trigger manually, optionally overriding the source CSV to demo a fault
scenario:

    airflow dags trigger pipelineguard_bronze_silver_gold
    airflow dags trigger pipelineguard_bronze_silver_gold \
        --conf '{"source_csv": "data/tests/fault_dataset.csv"}'
"""

import os
import sys
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

PROJECT_ROOT = os.environ.get("PROJECT_ROOT") or os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

DEFAULT_ARGS = {
    "owner": "pipelineguard-ai",
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
}


def _run_bronze(**context):
    from pipeline.stages import stage1_ingest

    dag_run = context.get("dag_run")
    source = (dag_run.conf.get("source_csv") if dag_run and dag_run.conf else None) or stage1_ingest.DEFAULT_SOURCE
    _, report = stage1_ingest.run(source)
    if report["rules_failed"]:
        print(f"WARNING: {report['rules_failed']} Bronze rule(s) failed -- see validation/reports/bronze_validation_report.json")
    return source


def _run_silver(**context):
    from pipeline.stages import stage2_transform

    source = context["ti"].xcom_pull(task_ids="bronze_ingest")
    _, report = stage2_transform.run(source)
    if report["rules_failed"]:
        print(f"WARNING: {report['rules_failed']} Silver rule(s) failed -- see validation/reports/silver_validation_report.json")
    return source


def _run_gold(**context):
    from pipeline.stages import stage3_serve

    source = context["ti"].xcom_pull(task_ids="silver_transform")
    _, report = stage3_serve.run(source)
    if report["rules_failed"]:
        print(f"WARNING: {report['rules_failed']} Gold rule(s) failed -- see validation/reports/gold_validation_report.json")


with DAG(
    dag_id="pipelineguard_bronze_silver_gold",
    description="Bronze -> Silver -> Gold medallion pipeline with Great Expectations validation at each boundary",
    default_args=DEFAULT_ARGS,
    schedule=None,
    start_date=datetime(2026, 7, 1),
    catchup=False,
    tags=["pipelineguard-ai"],
) as dag:

    bronze_task = PythonOperator(task_id="bronze_ingest", python_callable=_run_bronze)
    silver_task = PythonOperator(task_id="silver_transform", python_callable=_run_silver)
    gold_task = PythonOperator(task_id="gold_serve", python_callable=_run_gold)

    bronze_task >> silver_task >> gold_task
