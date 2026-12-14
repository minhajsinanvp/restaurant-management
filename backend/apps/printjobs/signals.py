"""Print-job signal hooks — print-jobs.md § Poll shortcut."""
from __future__ import annotations

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.core.models import Tenant
from apps.printjobs.models import PrintJob


@receiver(post_save, sender=PrintJob, dispatch_uid="printjobs.bump_poll_stamp")
def bump_poll_stamp_on_pending(sender, instance: PrintJob, **kwargs) -> None:
    """Any save that leaves a job pending (new job, retry) ends the shop's idle answer, so
    every print app runs a full poll next time. Queryset ``.update()`` sends no signal: code
    that makes jobs pending that way must call ``bump_poll_stamp`` itself."""
    if instance.status == PrintJob.Status.PENDING:
        from apps.printjobs.services import bump_poll_stamp

        bump_poll_stamp(instance.tenant_id)


@receiver(post_save, sender=Tenant, dispatch_uid="printjobs.forget_agent_auth_save")
@receiver(post_delete, sender=Tenant, dispatch_uid="printjobs.forget_agent_auth_delete")
def forget_agent_auth_on_shop_change(sender, instance: Tenant, **kwargs) -> None:
    """Any save of the shop (new print token, suspend, plan or module change) ends its idle
    poll answer, so the next poll runs the full token + shop-status checks (print-jobs.md
    § Idle answer before the shop lookup). Tenant has no queryset ``.update()`` callers."""
    from apps.printjobs.services import forget_agent_auth

    forget_agent_auth(instance.slug)
