# Phase 2 hot-path indexes (derived from selectors / reporting / cashdesk filters).
# CREATE INDEX CONCURRENTLY so a production deploy never blocks writes on these tables
# (atomic = False is required for CONCURRENTLY; Postgres only).

import django.db.models.functions.comparison
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('billing', '0005_gst_document_fields'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='invoice',
            index=models.Index(fields=['tenant', 'status', 'closed_at'], name='bill_inv_t_status_closed'),
        ),
        AddIndexConcurrently(
            model_name='invoice',
            index=models.Index(fields=['tenant', 'branch', 'status', 'closed_at'], name='bill_inv_t_br_status_closed'),
        ),
        AddIndexConcurrently(
            model_name='invoice',
            index=models.Index(models.F('tenant'), models.OrderBy(django.db.models.functions.comparison.Coalesce('closed_at', 'created_at'), descending=True), name='bill_inv_t_doc_at'),
        ),
        AddIndexConcurrently(
            model_name='payment',
            index=models.Index(fields=['tenant', 'recorded_at'], name='bill_pay_t_recorded'),
        ),
    ]
