from django.apps import AppConfig


class PrintjobsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.printjobs"
    label = "printjobs"
    verbose_name = "Print jobs"

    def ready(self) -> None:
        from apps.printjobs import signals  # noqa: F401  (post_save → poll stamp)
