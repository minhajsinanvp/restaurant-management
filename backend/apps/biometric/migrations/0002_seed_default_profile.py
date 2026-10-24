"""Default global profile for eSSL / ZKTeco push devices (biometric.md § Settings).

``settings`` stays empty: the driver's DEFAULTS apply until superadmin overrides a key.
"""
from django.db import migrations


def seed(apps, schema_editor):
    DeviceProfile = apps.get_model("biometric", "DeviceProfile")
    DeviceProfile.objects.get_or_create(
        code="essl-zk-push",
        defaults={
            "name": "eSSL / ZKTeco push (ADMS)",
            "driver": "zk_adms",
            "settings": {},
            "is_default": True,
            "notes": "Pilot: eSSL X2008, ZMM200_TFT, firmware 8.0.4.2, Push Service 2.0.36.",
        },
    )


class Migration(migrations.Migration):
    dependencies = [("biometric", "0001_initial")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
