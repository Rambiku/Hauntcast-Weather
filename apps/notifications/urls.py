from django.urls import path

from .views import (
    PushConfigView,
    PushDispatchView,
    PushPlacesView,
    PushSubscriptionDetailView,
    PushSubscriptionsView,
)

urlpatterns = [
    path("config", PushConfigView.as_view(), name="push-config"),
    path("subscriptions", PushSubscriptionsView.as_view(), name="push-subscriptions"),
    path("subscriptions/<uuid:subscription_id>/places", PushPlacesView.as_view(), name="push-places"),
    path("subscriptions/<uuid:subscription_id>", PushSubscriptionDetailView.as_view(), name="push-subscription"),
    path("dispatch", PushDispatchView.as_view(), name="push-dispatch"),
]
