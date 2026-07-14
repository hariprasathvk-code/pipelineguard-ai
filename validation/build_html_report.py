"""Runs the full Bronze -> Silver -> Gold pipeline and writes a single
consolidated HTML validation report (Moodle evidence).

Usage:
    python validation/build_html_report.py [source_csv]
"""

import os
import sys
from datetime import date, datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from pipeline.stages import stage1_ingest, stage2_transform, stage3_serve
from validation.html_report import render_html_report

REPORT_DIR = os.path.join(PROJECT_ROOT, "validation", "reports")
DEFAULT_SOURCE = stage1_ingest.DEFAULT_SOURCE


def build(source_csv=DEFAULT_SOURCE, reference_date=None):
    _, bronze_report = stage1_ingest.run(source_csv)
    _, silver_report = stage2_transform.run(source_csv)
    _, gold_report = stage3_serve.run(source_csv, reference_date=reference_date)

    html = render_html_report(
        [bronze_report, silver_report, gold_report],
        source=source_csv,
        generated_at=datetime.now().isoformat(timespec="seconds"),
    )

    os.makedirs(REPORT_DIR, exist_ok=True)
    report_path = os.path.join(REPORT_DIR, "pipeline_validation_report.html")
    with open(report_path, "w") as f:
        f.write(html)

    print(f"HTML validation report written to {report_path}")
    return report_path


if __name__ == "__main__":
    source = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SOURCE
    build(source)
