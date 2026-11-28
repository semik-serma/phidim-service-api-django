from django.urls import path
from . import consumers

websocket_urlpatterns = [
    # Notification WebSocket
    path(
        "ws/call/",
        consumers.CallConsumer.as_asgi()
    ),

    # Existing WebRTC video call WebSocket
    path(
        "ws/call/<str:room_name>/",
        consumers.CallConsumer.as_asgi()
    ),
]