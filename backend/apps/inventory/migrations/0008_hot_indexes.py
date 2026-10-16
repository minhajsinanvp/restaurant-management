# Phase 2 hot-path indexes (derived from selectors / reporting / cashdesk filters).
# CREATE INDEX CONCURRENTLY so a production deploy never blocks writes on these tables
# (atomic = False is required for CONCURRENTLY; Postgres only).

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('inventory', '0007_purchase_orders'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='stockmovement',
            index=models.Index(fields=['tenant', 'created_at'], name='inv_move_t_created'),
        ),
        AddIndexConcurrently(
            model_name='stockmovement',
            index=models.Index(fields=['tenant', 'stock_item', 'created_at'], name='inv_move_t_item_created'),
        ),
        AddIndexConcurrently(
            model_name='stockmovement',
            index=models.Index(fields=['tenant', 'kind', 'created_at'], name='inv_move_t_kind_created'),
        ),
    ]
