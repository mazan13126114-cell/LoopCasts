"""Step 6c: the 'Fix import issues' page and the date line of the cleaning report."""
from datetime import datetime

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.imports.models import ImportIssue, MappingRule
from apps.imports.tests import run_orders, write_orders_book
from apps.orders.models import Order

pytestmark = pytest.mark.django_db


def issue(field, raw, source="orders 2025.xlsx"):
    return ImportIssue.objects.create(run_id="r", source_file=source, row_ref="2", field=field, raw_value=raw, problem="x", severity="error")


def test_fix_page_is_staff_only(client):
    assert client.get(reverse("fix_issues")).status_code == 302
    assert client.post(reverse("fix_save_rule"), {"field": "country", "raw_value": "x", "target": "BE"}).status_code == 302
    assert MappingRule.objects.filter(raw_value="x").count() == 0


def test_fix_page_groups_by_field_and_raw_value_and_hides_empty_values(admin_client):
    issue("country", "Oostenrijk")
    issue("country", "oostenrijk ", source="orders 2026.xlsx")
    issue("country", "Zuid-Afrika")
    issue("level", "None", source="course catalogue.xlsx")  # nothing filled in: cannot be fixed with a rule
    issue("date", "garbage")  # not fixable with a rule: not shown at all
    page = admin_client.get(reverse("fix_issues"))
    todo = [(g["field"], g["raw"], g["count"]) for g in page.context["todo"]]
    assert todo == [("country", "Oostenrijk", 2), ("country", "Zuid-Afrika", 1)]
    assert [g["field"] for g in page.context["unfixable"]] == ["level"]
    assert b"Save rule" in page.content


def test_fix_page_full_flow_issue_to_rule_to_rerun(admin_client, tmp_path, settings):
    settings.RAW_DATA_DIR = tmp_path
    write_orders_book(tmp_path, [
        ["05/01/2025", "A", "a@example.com", "", "", "Oostenrijk", "Yearly subscription", 149, "2025-0001", None],
        ["06/01/2025", "B", "b@example.com", "", "", "oostenrijk ", "Yearly subscription", 149, "2025-0002", None],
    ])
    run_orders(tmp_path)
    assert ImportIssue.objects.filter(field="country").count() == 2

    todo = admin_client.get(reverse("fix_issues")).context["todo"]
    assert len(todo) == 1 and todo[0]["count"] == 2

    resp = admin_client.post(reverse("fix_save_rule"), {"field": "country", "raw_value": todo[0]["raw"], "target": "AT"}, follow=True)
    assert b"Rule saved" in resp.content
    rule = MappingRule.objects.get(field="country", raw_value="oostenrijk")
    assert rule.target_value == "AT" and "Fix import issues page" in rule.notes
    page = admin_client.get(reverse("fix_issues"))
    assert page.context["todo"] == [] and len(page.context["waiting"]) == 1 and page.context["commands"] == ["import_orders"]
    assert set(Order.objects.values_list("country", flat=True)) == {""}  # not applied until the re-run

    resp = admin_client.post(reverse("fix_rerun"), follow=True)
    assert b"import_orders finished" in resp.content
    assert set(Order.objects.values_list("country", flat=True)) == {"AT"}
    assert not ImportIssue.objects.filter(field="country").exists()
    assert admin_client.get(reverse("fix_issues")).context["waiting"] == []
    resp = admin_client.post(reverse("fix_rerun"), follow=True)
    assert b"Nothing to re-run" in resp.content


def test_fix_page_rejects_bad_targets(admin_client):
    issue("country", "Atlantis")
    bad = [
        {"field": "country", "raw_value": "Atlantis", "target": "not-a-code"},
        {"field": "country", "raw_value": "Atlantis", "target_other": "ABC"},
        {"field": "country", "raw_value": "Atlantis", "target_other": "1"},
        {"field": "date", "raw_value": "Atlantis", "target": "BE"},
        {"field": "level", "raw_value": "None", "target": "beginner"},
    ]
    for data in bad:
        admin_client.post(reverse("fix_save_rule"), data)
    assert MappingRule.objects.filter(field__in=["country", "level"], raw_value__in=["atlantis", "none", "not-a-code", "abc", "1"]).count() == 0
    admin_client.post(reverse("fix_save_rule"), {"field": "country", "raw_value": "Atlantis", "target_other": "zz"})
    assert MappingRule.objects.get(field="country", raw_value="atlantis").target_value == "ZZ"


def test_fix_page_rerun_is_blocked_in_demo_mode(admin_client, settings):
    issue("country", "Oostenrijk")
    MappingRule.objects.create(field="country", raw_value="oostenrijk", target_value="AT")
    settings.DEMO_MODE = True
    resp = admin_client.post(reverse("fix_rerun"), follow=True)
    assert b"DEMO_MODE" in resp.content and b"import_orders stopped" in resp.content


def test_report_counts_ambiguous_dates_and_swaps(tmp_path, settings):
    settings.REPORTS_DIR = tmp_path / "reports"
    write_orders_book(tmp_path, [
        ["03/04/2025", "A", "a@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0001", None],  # ambiguous: 3 April or 4 March
        ["03/25/2025", "B", "b@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0002", None],  # impossible day-first: swapped
        ["13/01/2025", "C", "c@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0003", None],  # clear
        ["05/05/2025", "D", "d@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0004", None],  # same numbers: not ambiguous
        [datetime(2025, 2, 3), "E", "e@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0005", None],  # real date cell: not counted
    ])
    run_orders(tmp_path)
    call_command("cleaning_report", stdout=open(tmp_path / "o.txt", "w"))
    text = (tmp_path / "reports" / "cleaning_report.md").read_text(encoding="utf-8")
    assert "- Ambiguous day/month dates (both numbers 12 or less, read day-first as agreed): 1" in text
    assert "- Swaps made (month-first text turned into day-first because the month was above 12): 1" in text
