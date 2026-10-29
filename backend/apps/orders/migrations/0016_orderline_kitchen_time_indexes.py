# Service speed indexes (service-speed.md § 2–3): the shop's sends in a date range (report)
# and one item's sends of the last 30 days (learned normal minutes). Partial (fired lines
# only). CREATE INDEX CONCURRENTLY so a production deploy never blocks writes on order lines
# (atomic = False is required for CONCURRENTLY; Postgres only) — as 0007_hot_indexes.

from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('orders', '0015_orderline_kitchen_times'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='orderline',
            index=models.Index(condition=models.Q(('sent_at__isnull', False)), fields=['tenant', 'sent_at'], name='ord_line_t_sent'),
        ),
        AddIndexConcurrently(
            model_name='orderline',
            index=models.Index(condition=models.Q(('sent_at__isnull', False)), fields=['tenant', 'menu_item', 'sent_at'], name='ord_line_t_item_sent'),
        ),
    ]
