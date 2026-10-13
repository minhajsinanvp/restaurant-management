"""Seed invoice counters from the highest existing ``YYYY-NNNN`` number per shop/FY.

Existing invoices keep their numbers (legacy open bills keep theirs at close); new closes
continue the same series without collisions. ``next_document_number`` also self-seeds
lazily, so this is a belt-and-braces step for shops with history.
"""
import re
import uuid

from django.db import migrations

_NUM = re.compile(r"^(\d{4})-(\d+)$")


def seed(apps, schema_editor):
    Invoice = apps.get_model("billing", "Invoice")
    DocumentSequence = apps.get_model("fiscal", "DocumentSequence")
    best: dict[tuple, int] = {}
    for tenant_id, number in Invoice.objects.values_list("tenant_id", "number").iterator():
        m = _NUM.match(number or "")
        if not m:
            continue
        key = (tenant_id, m.group(1))
        best[key] = max(best.get(key, 0), int(m.group(2)))
    for (tenant_id, fy), value in best.items():
        seq, created = DocumentSequence.objects.get_or_create(
            tenant_id=tenant_id,
            doc_kind="invoice",
            series="",
            financial_year=fy,
            defaults={"id": uuid.uuid4(), "next_value": value + 1},
        )
        if not created and seq.next_value <= value:
            seq.next_value = value + 1
            seq.save(update_fields=["next_value"])


class Migration(migrations.Migration):
    dependencies = [
        ("fiscal", "0001_initial"),
    ]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
