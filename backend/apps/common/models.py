"""Soft-delete helpers: delete() sets is_active=False; restore in Django admin."""

from __future__ import annotations

from django.db import models


class SoftDeleteQuerySet(models.QuerySet):
    def delete(self):
        """Soft-delete every row in the queryset."""
        n = super().update(is_active=False)
        return n, {self.model._meta.label: n}

    def hard_delete(self):
        return super().delete()

    def alive(self):
        return self.filter(is_active=True)

    def dead(self):
        return self.filter(is_active=False)

    def restore(self):
        return super().update(is_active=True)


class SoftDeleteManager(models.Manager):
    """Default manager — only live (is_active=True) rows."""

    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db).filter(is_active=True)


class AllObjectsManager(models.Manager):
    """Includes soft-deleted rows (for Django admin / recovery)."""

    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db)


class SoftDeleteModel(models.Model):
    """
    Abstract base: every model delete is soft.
    Recover by setting is_active=True (admin or restore()).
    """

    is_active = models.BooleanField(
        default=True,
        db_index=True,
        help_text="False = soft-deleted. Set True in Django admin to recover.",
    )

    objects = SoftDeleteManager()
    all_objects = AllObjectsManager()

    class Meta:
        abstract = True

    def delete(self, using=None, keep_parents=False):
        self.is_active = False
        update_fields = ["is_active"]
        if any(f.name == "updated_at" for f in self._meta.local_fields):
            update_fields.append("updated_at")
        self.save(using=using, update_fields=update_fields)

    def hard_delete(self, using=None, keep_parents=False):
        return super().delete(using=using, keep_parents=keep_parents)

    def restore(self):
        self.is_active = True
        self.save(update_fields=["is_active"])


class SoftDeleteAdminMixin:
    """Admin: show deleted rows, filter by is_active, delete = soft."""

    list_filter = ("is_active",)

    def get_queryset(self, request):
        # Prefer all_objects so soft-deleted rows are recoverable
        model = self.model
        if hasattr(model, "all_objects"):
            qs = model.all_objects.get_queryset()
        else:
            qs = super().get_queryset(request)
        ordering = self.get_ordering(request)
        if ordering:
            qs = qs.order_by(*ordering)
        return qs

    def get_list_display(self, request):
        display = list(super().get_list_display(request))
        if "is_active" not in display:
            display.append("is_active")
        return display

    def get_list_filter(self, request):
        filters = list(super().get_list_filter(request) or ())
        if "is_active" not in filters:
            filters = ["is_active", *filters]
        return filters

    def delete_model(self, request, obj):
        obj.delete()  # soft

    def delete_queryset(self, request, queryset):
        queryset.delete()  # soft
