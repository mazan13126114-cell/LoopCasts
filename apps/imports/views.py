"""Staff page 'Fix import issues': turn recurring import problems into MappingRules, then re-run the affected imports."""
import io
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.management import call_command
from django.core.management.base import CommandError
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from apps.orders.forms import COUNTRIES
from apps.orders.models import Product

from .importers import bank, courses, invoices, newsletter, orders, users
from .models import ImportIssue, MappingRule
from .textutil import norm_key

# ImportIssue.field  ->  MappingRule.field (only these problems can be solved by adding a rule)
ISSUE_FIELD_TO_RULE = {"country": "country", "product": "product", "level": "level", "fill colour": "fill_colour"}

# source file name of an issue -> the import command that produced it (built from the importers, so it cannot drift)
SOURCE_TO_COMMAND = {
    **{Path(rel).name: "import_orders" for rel, _year in orders.SOURCES},
    Path(invoices.SOURCE).name: "import_invoices",
    Path(courses.CATALOGUE).name: "import_courses",
    Path(courses.VIMEO).name: "import_courses",
    Path(bank.SOURCE).name: "import_bank",
    Path(users.SOURCE).name: "import_users",
    Path(newsletter.LIST_FILE).name: "import_newsletter",
}
RUN_ORDER = ["import_courses", "import_orders", "import_invoices", "import_bank", "import_users", "import_newsletter"]
# Raw values that mean "nothing was filled in": a rule cannot fix those, the source file has to.
EMPTY_RAW = {"", "none", "null", "nan"}


def target_choices(rule_field):
    """[(value, label)] a staff member may choose for this kind of rule."""
    if rule_field == "country":
        return list(COUNTRIES)
    if rule_field == "product":
        return [(p.code, p.name) for p in Product.objects.all()]
    if rule_field == "level":
        return [("beginner", "Beginner"), ("intermediate", "Intermediate"), ("advanced", "Advanced")]
    if rule_field == "fill_colour":
        return [("open", "Open (not paid)"), ("paid", "Paid"), ("paid_wrong_amount", "Paid, wrong amount"), ("cancelled", "Cancelled")]
    return []


def collect_groups():
    """Unresolved issues grouped by (field, raw value). Returns (groups waiting for a decision, groups that have a rule and wait for a re-run)."""
    buckets = defaultdict(lambda: {"count": 0, "files": set(), "raw": None})
    issues = ImportIssue.objects.filter(resolved=False, field__in=ISSUE_FIELD_TO_RULE).order_by("id")
    for field, raw, source in issues.values_list("field", "raw_value", "source_file"):
        bucket = buckets[(field, norm_key(raw))]  # "Oostenrijk" and "oostenrijk " are the same problem
        bucket["count"] += 1
        bucket["files"].add(source)
        if bucket["raw"] is None:
            bucket["raw"] = raw
    existing = {(r.field, r.raw_value) for r in MappingRule.objects.all()}
    todo, waiting, unfixable = [], [], []
    for (field, key), info in sorted(buckets.items()):
        rule_field, raw = ISSUE_FIELD_TO_RULE[field], info["raw"]
        group = {"field": field, "rule_field": rule_field, "raw": raw, "count": info["count"], "files": sorted(info["files"]),
                 "choices": target_choices(rule_field)}
        if key in EMPTY_RAW and rule_field != "fill_colour":
            unfixable.append(group)
        elif (rule_field, key) in existing:
            waiting.append(group)
        else:
            todo.append(group)
    return todo, waiting, unfixable


@staff_member_required
def fix_issues(request):
    todo, waiting, unfixable = collect_groups()
    commands = sorted({SOURCE_TO_COMMAND[f] for g in waiting for f in g["files"] if f in SOURCE_TO_COMMAND}, key=RUN_ORDER.index)
    return render(request, "imports/fix_issues.html", {
        "todo": todo, "waiting": waiting, "unfixable": unfixable, "commands": commands,
        "rules": MappingRule.objects.order_by("-created_at")[:15], "demo_mode": settings.DEMO_MODE,
    })


@staff_member_required
@require_POST
def save_rule(request):
    issue_field = request.POST.get("field", "")
    raw = request.POST.get("raw_value", "")
    rule_field = ISSUE_FIELD_TO_RULE.get(issue_field)
    if rule_field is None:
        messages.error(request, "This kind of problem cannot be fixed with a rule.")
        return redirect("fix_issues")
    target = (request.POST.get("target_other") or request.POST.get("target") or "").strip()
    if rule_field == "country" and request.POST.get("target_other"):
        target = target.upper()
        if len(target) != 2 or not target.isalpha():
            messages.error(request, "A country code has exactly two letters, for example ZA.")
            return redirect("fix_issues")
    elif target not in {value for value, _ in target_choices(rule_field)}:
        messages.error(request, "Choose one of the offered values.")
        return redirect("fix_issues")
    if norm_key(raw) in EMPTY_RAW and rule_field != "fill_colour":
        messages.error(request, "An empty value cannot be mapped; fix it in the source file.")
        return redirect("fix_issues")
    rule, created = MappingRule.objects.update_or_create(
        field=rule_field, raw_value=norm_key(raw),
        defaults={"target_value": target, "notes": f"added on the Fix import issues page by {request.user.get_username()}"},
    )
    messages.success(request, f"Rule saved: {rule.field} '{rule.raw_value}' means '{rule.target_value}'. Click 'Re-run affected imports' to apply it.")
    return redirect("fix_issues")


@staff_member_required
@require_POST
def rerun_imports(request):
    _, waiting, _ = collect_groups()
    commands = sorted({SOURCE_TO_COMMAND[f] for g in waiting for f in g["files"] if f in SOURCE_TO_COMMAND}, key=RUN_ORDER.index)
    if not commands:
        messages.info(request, "Nothing to re-run: no saved rule is waiting for an import.")
        return redirect("fix_issues")
    for name in commands:
        out = io.StringIO()
        try:
            call_command(name, raw_dir=str(settings.RAW_DATA_DIR), stdout=out)
        except (CommandError, OSError) as exc:  # demo mode, missing raw files, missing columns ...
            messages.error(request, f"{name} stopped: {str(exc).splitlines()[0]}")
            return redirect("fix_issues")
        messages.success(request, f"{name} finished.")
    todo, waiting, _ = collect_groups()
    messages.info(request, f"{len(todo)} problem group(s) still need a decision, {len(waiting)} waiting for a re-run.")
    return redirect("fix_issues")
