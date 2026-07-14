"""Unit tests for the HTML validation report renderer."""

from validation.html_report import render_html_report

PASSING_REPORT = {
    "stage": "bronze",
    "rules": [
        {"rule_id": 1, "name": "null_check", "fault_category": "data_type_error", "success": True, "details": {}},
    ],
}

FAILING_REPORT = {
    "stage": "silver",
    "rules": [
        {"rule_id": 8, "name": "transformation_correctness", "fault_category": "schema_mismatch",
         "success": False, "details": {"total_amount": {"bad_rows": [2]}}},
    ],
}


class TestRenderHtmlReport:
    def test_counts_pass_and_fail_correctly(self):
        html = render_html_report([PASSING_REPORT, FAILING_REPORT], source="test.csv", generated_at="2026-07-13")
        assert ">1<" in html  # passed count
        assert 'badge pass">PASS' in html
        assert 'badge fail">FAIL' in html

    def test_escapes_html_special_characters_in_details(self):
        malicious_report = {
            "stage": "gold",
            "rules": [{"rule_id": 11, "name": "completeness_check", "fault_category": "lineage_break",
                       "success": False, "details": {"x": "<script>alert(1)</script>"}}],
        }
        html = render_html_report([malicious_report], source="test.csv", generated_at="2026-07-13")
        assert "<script>alert(1)</script>" not in html
        assert "&lt;script&gt;" in html

    def test_includes_all_stage_names(self):
        html = render_html_report([PASSING_REPORT, FAILING_REPORT], source="test.csv", generated_at="2026-07-13")
        assert "bronze" in html
        assert "silver" in html
