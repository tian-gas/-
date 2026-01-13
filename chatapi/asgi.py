"""
ASGI config for chatapi project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/4.2/howto/deployment/asgi/
"""

import os

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.core.asgi import get_asgi_application


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "chatapi.settings")

django_asgi_app = get_asgi_application()
from chat import routing
# from chat.routing import websocket_urlpatterns
from chat.middlewares import JWTAuthMiddleware

# application = ProtocolTypeRouter(
#     {
#         "http": django_asgi_app,
#         "websocket": JWTAuthMiddleware(URLRouter(websocket_urlpatterns)),
#     }
# )

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": JWTAuthMiddleware(
        URLRouter(
            routing.websocket_urlpatterns
        )
    ),
})