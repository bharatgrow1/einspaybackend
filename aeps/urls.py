from django.urls import path
from .views import AEPSCallbackView

urlpatterns = [
    path("callback/", AEPSCallbackView.as_view(), name="aeps-callback"),
]
