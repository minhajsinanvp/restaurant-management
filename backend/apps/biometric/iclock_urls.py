"""Mounted at ``/iclock/`` (outside /api/v1/: the firmware fixes these paths, with no trailing
slash and an optional ``.aspx``)."""
from django.urls import re_path

from apps.biometric import iclock_views

urlpatterns = [
    re_path(r"^cdata(?:\.aspx)?$", iclock_views.cdata, name="iclock-cdata"),
    re_path(r"^getrequest(?:\.aspx)?$", iclock_views.getrequest, name="iclock-getrequest"),
    re_path(r"^devicecmd(?:\.aspx)?$", iclock_views.devicecmd, name="iclock-devicecmd"),
]
