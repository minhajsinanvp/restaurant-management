from django.apps import AppConfig


class CashdeskConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.cashdesk"
    label = "cashdesk"
    verbose_name = "Cash desk / day close"
