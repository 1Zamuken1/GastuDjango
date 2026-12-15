"""URLs del API REST para agente_financiero."""

from django.urls import path
from .api_views import chat_view, editar_mensaje_view, limpiar_view, modos_view, resolver_accion_view
from .alertas_views import alertas_view

urlpatterns = [
    path("agente/chat/", chat_view, name="agente_chat"),
    path("agente/chat/<int:pk>/editar/", editar_mensaje_view, name="agente_editar_mensaje"),
    path("agente/modos/", modos_view, name="agente_modos"),
    path("agente/limpiar/", limpiar_view, name="agente_limpiar"),
    path("agente/alertas/", alertas_view, name="agente_alertas"),
    path("agente/acciones/<str:token>/confirmar/", resolver_accion_view,
         {"decision": "confirmar"}, name="agente_confirmar_accion"),
    path("agente/acciones/<str:token>/cancelar/", resolver_accion_view,
         {"decision": "cancelar"}, name="agente_cancelar_accion"),
]
