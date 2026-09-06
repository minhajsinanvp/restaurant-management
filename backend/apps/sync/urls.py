from django.urls import path

from apps.sync.views import sync_transactions

urlpatterns = [
    path("transactions/", sync_transactions, name="sync-transactions"),
]
