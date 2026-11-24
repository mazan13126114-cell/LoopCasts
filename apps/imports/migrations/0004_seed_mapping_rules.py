import json
import re
import unicodedata
from pathlib import Path

from django.db import migrations

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "mapping_rules_seed.json"


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s.casefold()).strip()


def seed(apps, schema_editor):
    MappingRule = apps.get_model("imports", "MappingRule")
    for item in json.loads(FIXTURE.read_text(encoding="utf-8")):
        MappingRule.objects.get_or_create(
            field=item["field"], raw_value=norm(item["raw_value"]),
            defaults={"target_value": item["target_value"], "notes": item["notes"]},
        )


class Migration(migrations.Migration):
    dependencies = [("imports", "0003_mappingrule")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
