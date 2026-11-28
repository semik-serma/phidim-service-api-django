# from django.urls import path
# from .consumers import ChatConsumer

# websocket_urlpatterns = [
#     path(
#         "ws/chat/<int:booking_id>/",
#         ChatConsumer.as_asgi(),
#     ),
# ]

from django.urls import re_path
from chat.consumers import ChatConsumer

websocket_urlpatterns = [
    re_path(
        r"ws/chat/(?P<booking_id>\d+)/$",
        ChatConsumer.as_asgi()
    ),
]