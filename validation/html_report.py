"""Renders validation-rule results as a self-contained HTML report.

Great Expectations' own "Data Docs" HTML generation assumes every rule is
a native GE Expectation object -- but rules 3, 8, and 12 are deliberately
plain pandas checks (see validation/rules/rules.py docstrings for why),
so native Data Docs would silently omit a quarter of our rules. This
renders directly from the same JSON-shaped report dicts stage1/2/3
already produce, so every rule shows up regardless of how it's
implemented underneath.
"""

import html as html_lib

STAGE_ORDER = ["bronze", "silver", "gold"]

_PAGE_TEMPLATE = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>PipelineGuard AI -- Validation Report</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Arial, sans-serif; margin: 2rem; color: #1a1a1a; background: #fafafa; }}
  h1 {{ margin-bottom: 0.2rem; }}
  .meta {{ color: #555; margin-bottom: 1.5rem; }}
  .summary {{ display: flex; gap: 1rem; margin-bottom: 2rem; }}
  .summary-card {{ padding: 1rem 1.5rem; border-radius: 8px; background: white; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
  .summary-card .n {{ font-size: 2rem; font-weight: 700; }}
  .summary-card.pass .n {{ color: #1a7f37; }}
  .summary-card.fail .n {{ color: #cf222e; }}
  table {{ width: 100%; border-collapse: collapse; background: white; box-shadow: 0 1px 3px rgba(0,0,0,0.1); margin-bottom: 2rem; }}
  th, td {{ text-align: left; padding: 0.6rem 1rem; border-bottom: 1px solid #eee; font-size: 0.92rem; }}
  th {{ background: #f0f0f0; text-transform: uppercase; font-size: 0.75rem; letter-spacing: 0.03em; }}
  .badge {{ display: inline-block; padding: 0.15rem 0.6rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }}
  .badge.pass {{ background: #dafbe1; color: #1a7f37; }}
  .badge.fail {{ background: #ffebe9; color: #cf222e; }}
  .stage-header {{ margin-top: 2rem; text-transform: capitalize; }}
  .details {{ font-family: monospace; font-size: 0.8rem; color: #555; max-width: 500px; overflow-wrap: break-word; }}
</style>
</head>
<body>
<h1>PipelineGuard AI &mdash; Validation Report</h1>
<div class="meta">Source: {source} &nbsp;|&nbsp; Generated: {generated_at}</div>
<div class="summary">
  <div class="summary-card pass"><div class="n">{total_passed}</div>passed</div>
  <div class="summary-card fail"><div class="n">{total_failed}</div>failed</div>
  <div class="summary-card"><div class="n">{total_rules}</div>total rules</div>
</div>
{stage_sections}
</body>
</html>
"""

_STAGE_SECTION_TEMPLATE = """
<h2 class="stage-header">{stage} layer</h2>
<table>
  <tr><th>Rule</th><th>Name</th><th>Fault Category</th><th>Status</th><th>Details</th></tr>
  {rows}
</table>
"""

_ROW_TEMPLATE = """<tr>
  <td>#{rule_id}</td>
  <td>{name}</td>
  <td>{fault_category}</td>
  <td><span class="badge {badge_class}">{status}</span></td>
  <td class="details">{details}</td>
</tr>"""


def render_html_report(stage_reports, source, generated_at):
    """stage_reports: list of report dicts (as produced by stage1/2/3's
    write_report), one per stage, in bronze/silver/gold order.
    Returns the report as a single self-contained HTML string.
    """
    all_rules = [r for report in stage_reports for r in report["rules"]]
    total_passed = sum(1 for r in all_rules if r["success"])
    total_failed = len(all_rules) - total_passed

    stage_sections = []
    for report in stage_reports:
        rows = []
        for r in report["rules"]:
            success = r["success"]
            details = "" if success else html_lib.escape(str(r["details"]))[:300]
            rows.append(_ROW_TEMPLATE.format(
                rule_id=r["rule_id"],
                name=html_lib.escape(r["name"]),
                fault_category=html_lib.escape(r["fault_category"]),
                badge_class="pass" if success else "fail",
                status="PASS" if success else "FAIL",
                details=details,
            ))
        stage_sections.append(_STAGE_SECTION_TEMPLATE.format(
            stage=html_lib.escape(report["stage"]),
            rows="\n  ".join(rows),
        ))

    return _PAGE_TEMPLATE.format(
        source=html_lib.escape(str(source)),
        generated_at=html_lib.escape(str(generated_at)),
        total_passed=total_passed,
        total_failed=total_failed,
        total_rules=len(all_rules),
        stage_sections="\n".join(stage_sections),
    )
