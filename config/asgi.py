# import os

# os.environ.setdefault(
#     "DJANGO_SETTINGS_MODULE",
#     "config.settings",
# )

# from django.core.asgi import get_asgi_application

# django_asgi_app = get_asgi_application()

# from channels.routing import (
#     ProtocolTypeRouter,
#     URLRouter,
# )

# from channels.security.websocket import (
#     AllowedHostsOriginValidator,
# )

# # Adjust middleware path to match your project
# from websocket.middleware import JWTAuthMiddleware

# # Separate routing imports
# from chat.routing import websocket_urlpatterns as chat_routes
# from websocket.routing import websocket_urlpatterns as location_routes 
# from videocall.routing import websocket_urlpatterns as videocall_routes


# application = ProtocolTypeRouter({
#     "http": django_asgi_app,

#     "websocket": AllowedHostsOriginValidator(
#         JWTAuthMiddleware(
#             URLRouter([
#                 *chat_routes,
#                 *location_routes,
#                 *videocall_routes,
#             ])
#         )
#     ),
# })

import os

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings",
)

from django.core.asgi import get_asgi_application

django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator

from websocket.middleware import JWTAuthMiddleware
from chat.routing import websocket_urlpatterns as chat_routes
from websocket.routing import websocket_urlpatterns as location_routes
from videocall.routing import websocket_urlpatterns as videocall_routes


jwt_websocket_app = JWTAuthMiddleware(
    URLRouter([
        *chat_routes,
        *location_routes,
        *videocall_routes,
    ])
)

origin_checked_app = AllowedHostsOriginValidator(jwt_websocket_app)


async def websocket_application(scope, receive, send):
    has_origin = any(
        name.lower() == b"origin"
        for name, _ in scope.get("headers", [])
    )

    if has_origin:
        return await origin_checked_app(scope, receive, send)

    # Native mobile connections may omit Origin.
    return await jwt_websocket_app(scope, receive, send)


application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": websocket_application,
})
