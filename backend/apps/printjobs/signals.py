"""Print-job signal hooks — print-jobs.md § Poll shortcut."""
from __future__ import annotations

from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.printjobs.models import PrintJob


@receiver(post_save, sender=PrintJob, dispatch_uid="printjobs.bump_poll_stamp")
def bump_poll_stamp_on_pending(sender, instance: PrintJob, **kwargs) -> None:
    """Any save that leaves a job pending (new job, retry) ends the shop's idle answer, so
    every print app runs a full poll next time. Queryset ``.update()`` sends no signal: code
    that makes jobs pending that way must call ``bump_poll_stamp`` itself."""
    if instance.status == PrintJob.Status.PENDING:
        from apps.printjobs.services import bump_poll_stamp

        bump_poll_stamp(instance.tenant_id)
