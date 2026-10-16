# Phase 2 hot-path indexes (derived from selectors / reporting / cashdesk filters).
# CREATE INDEX CONCURRENTLY so a production deploy never blocks writes on these tables
# (atomic = False is required for CONCURRENTLY; Postgres only).

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('orders', '0006_branch_support'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='order',
            index=models.Index(fields=['tenant', 'status', 'created_at'], name='ord_order_t_status_created'),
        ),
        AddIndexConcurrently(
            model_name='order',
            index=models.Index(fields=['tenant', 'branch', 'status', 'created_at'], name='ord_order_t_br_status_created'),
        ),
        AddIndexConcurrently(
            model_name='order',
            index=models.Index(fields=['tenant', 'created_at'], name='ord_order_t_created'),
        ),
        AddIndexConcurrently(
            model_name='orderline',
            index=models.Index(fields=['tenant', 'status', 'updated_at'], name='ord_line_t_status_updated'),
        ),
    ]
