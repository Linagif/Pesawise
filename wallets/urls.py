from django.urls import path

from . import views

app_name = "wallets"
urlpatterns = [
    path("", views.account_list, name="list"),
    path("add/", views.account_add, name="add"),
    path("transfer/", views.transfer_add, name="transfer"),
    path("<int:pk>/edit/", views.account_edit, name="edit"),
    path("<int:pk>/delete/", views.account_delete, name="delete"),
    path("<int:pk>/adjust/", views.adjustment_add, name="adjust"),
    path("adjustments/<int:pk>/edit/", views.adjustment_edit, name="adjustment_edit"),
    path("adjustments/<int:pk>/delete/", views.adjustment_delete, name="adjustment_delete"),
]
