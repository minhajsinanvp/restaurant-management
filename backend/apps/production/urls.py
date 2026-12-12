from django.urls import path

from apps.production import views

urlpatterns = [
    path("recipes/", views.recipes_view, name="production-recipes"),
    path("recipes/<uuid:menu_item_id>/", views.recipe_detail_view, name="production-recipe-detail"),
]
