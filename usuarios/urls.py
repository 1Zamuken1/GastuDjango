from django.urls import path
from . import views

urlpatterns = [
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('demo/', views.entrar_demo_view, name='entrar_demo'),
    path('perfil/', views.perfil_view, name='perfil'),
    path('perfil/avatar/', views.cambiar_avatar_view, name='cambiar_avatar'),
]