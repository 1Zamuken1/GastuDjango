from django.shortcuts import render, redirect
from django_ratelimit.decorators import ratelimit
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.conf import settings

from .forms import UsuarioCreationForm, LoginForm, PerfilForm
from .demo import MENSAJE_BLOQUEO, es_cuenta_demo, obtener_cuenta_demo
from .services import AVATARES, avatar_de, cambiar_avatar, foto_de_perfil
from notificaciones.preferencias.models import PreferenciasAlertas
from notificaciones.preferencias.forms import PreferenciasAlertasForm
from notificaciones.preferencias.service import PreferenciasService


# ──────────────────────────────────────────────────────────────
#  REGISTER
# ──────────────────────────────────────────────────────────────

@ratelimit(key='ip', rate='10/h', method='POST', block=False)
def register_view(request):
    if getattr(request, 'limited', False):
        messages.error(request, 'Demasiadas solicitudes de registro. Por favor intenta mas tarde.')
        form = UsuarioCreationForm()
        return render(request, 'usuarios/register.html', {'form': form}, status=429)
    """
    Registro de nuevos usuarios. Guarda en usuarios_usuario.
    La cuenta se identifica por EMAIL (unico), no por username.
    Siempre muestra el formulario, independiente del estado de sesion.
    """
    if request.method == 'POST':
        form = UsuarioCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            messages.success(request, f'Bienvenido, {user.nombre_usuario}. Tu cuenta ha sido creada.')
            return redirect(settings.LOGIN_REDIRECT_URL)
    else:
        form = UsuarioCreationForm()

    return render(request, 'usuarios/register.html', {'form': form})


# ──────────────────────────────────────────────────────────────
#  LOGIN
# ──────────────────────────────────────────────────────────────


@ratelimit(key='ip', rate='5/m', method='POST', block=False)
@ratelimit(key='gastu_django.ratelimit_keys.email_login', rate='20/h', method='POST', block=False)
def login_view(request):
    """
    Login de usuarios por EMAIL + contrasena.
    Redirige al dashboard si el usuario ya esta autenticado.
    Respeta el parametro ?next= para redireccion post-login.
    """
    if getattr(request, 'limited', False):
        messages.error(request, 'Demasiados intentos de inicio de sesión. Por favor intenta más tarde.')
        form = LoginForm(request)
        return render(request, 'usuarios/login.html', _contexto_login(form), status=429)

    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)

    if request.method == 'POST':
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            next_url = request.POST.get('next') or request.GET.get('next')
            if next_url and url_has_allowed_host_and_scheme(url=next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            if user.rol == 'ADMIN' or user.is_staff:
                return redirect('/admin-panel/')
            return redirect(settings.LOGIN_REDIRECT_URL)
    else:
        form = LoginForm(request)

    return render(request, 'usuarios/login.html', _contexto_login(form))


def _contexto_login(form):
    """Contexto del login: el form y si se muestra la tarjeta de la cuenta demo."""
    return {'form': form, 'demo_disponible': obtener_cuenta_demo() is not None}


# ──────────────────────────────────────────────────────────────
#  CUENTA DEMO
# ──────────────────────────────────────────────────────────────

@require_POST
@ratelimit(key='ip', rate='20/h', method='POST', block=False)
def entrar_demo_view(request):
    """
    Inicia sesion en la cuenta demo compartida con un clic (sin contrasena).
    Solo por POST con CSRF, para que otro sitio no pueda cambiar la sesion.
    """
    if getattr(request, 'limited', False):
        messages.error(request, 'Demasiados intentos. Por favor intenta mas tarde.')
        return redirect('login')
    demo = obtener_cuenta_demo()
    if demo is None:
        messages.error(request, 'La cuenta demo todavia no esta disponible.')
        return redirect('login')
    login(request, demo, backend='django.contrib.auth.backends.ModelBackend')
    return redirect(settings.LOGIN_REDIRECT_URL)


# ──────────────────────────────────────────────────────────────
#  LOGOUT
# ──────────────────────────────────────────────────────────────

def logout_view(request):
    """
    Cierra la sesion y redirige al home de la landing.

    Solo por POST (con CSRF): por GET cualquier sitio podria cerrar la sesion
    de la victima con un <img src="/logout/">. Un GET no cierra nada.
    """
    if request.method == 'POST':
        logout(request)
        return redirect(settings.LOGOUT_REDIRECT_URL)
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return redirect(settings.LOGOUT_REDIRECT_URL)


# ──────────────────────────────────────────────────────────────
#  PERFIL
# ──────────────────────────────────────────────────────────────

@login_required
def perfil_view(request):
    """
    Vista de perfil con 4 tabs.
    Para AJAX (X-Requested-With: XMLHttpRequest) responde JSON.
    Para navegacion normal responde HTML.
    """
    perfil_form = PerfilForm(instance=request.user)
    password_form = PasswordChangeForm(request.user)

    preferencias, _ = PreferenciasAlertas.objects.get_or_create(
        usuario=request.user,
    )
    preferencias_form = PreferenciasAlertasForm(instance=preferencias)

    tab_activo = request.GET.get('tab', 'datos')
    tabs_validas = {'datos', 'preferencias', 'notificaciones'}
    if tab_activo not in tabs_validas:
        tab_activo = 'datos'

    # AJAX POST — devuelve JSON en lugar de redirect
    if request.method == 'POST':
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

        # La cuenta demo es compartida: nadie le cambia el correo, la clave ni la borra.
        acciones_bloqueadas = ('eliminar_cuenta', 'actualizar_datos', 'cambiar_password')
        if es_cuenta_demo(request.user) and any(a in request.POST for a in acciones_bloqueadas):
            if is_ajax:
                return JsonResponse({'ok': False, 'msg': MENSAJE_BLOQUEO}, status=403)
            messages.error(request, MENSAJE_BLOQUEO)
            return redirect('perfil')

        if 'eliminar_cuenta' in request.POST:
            try:
                password = request.POST.get('password_confirmacion', '')
                if request.user.has_usable_password() and not request.user.check_password(password):
                    if is_ajax:
                        return JsonResponse({'ok': False, 'msg': 'La contrasena es incorrecta.'})
                    messages.error(request, 'La contrasena es incorrecta.')
                    return redirect('perfil')

                # Desconectar signals de movimientos para evitar errores
                # durante el CASCADE delete del usuario
                from django.db.models.signals import post_save, post_delete
                from movimientos.models import Movimiento
                from movimientos.signals import (
                    actualizar_resumen_al_guardar,
                    actualizar_resumen_al_eliminar,
                )
                post_save.disconnect(actualizar_resumen_al_guardar, sender=Movimiento)
                post_delete.disconnect(actualizar_resumen_al_eliminar, sender=Movimiento)

                try:
                    request.user.delete()
                finally:
                    post_save.connect(actualizar_resumen_al_guardar, sender=Movimiento)
                    post_delete.connect(actualizar_resumen_al_eliminar, sender=Movimiento)

                logout(request)
                if is_ajax:
                    return JsonResponse({'ok': True, 'redirect': '/'})
                messages.success(request, 'Tu cuenta ha sido eliminada permanentemente.')
                return redirect('/')
            except Exception as e:
                if is_ajax:
                    return JsonResponse({'ok': False, 'msg': f'Error al eliminar: {str(e)}'})
                raise


        if 'actualizar_datos' in request.POST:
            perfil_form = PerfilForm(request.POST, instance=request.user)
            if perfil_form.is_valid():
                perfil_form.save()
                if is_ajax:
                    return JsonResponse({'ok': True, 'mensaje': 'Datos personales actualizados.'})
                messages.success(request, 'Datos personales actualizados correctamente.')
                return redirect('perfil')
            if is_ajax:
                return JsonResponse({'ok': False, 'errors': perfil_form.errors})

        elif 'cambiar_password' in request.POST:
            if request.user.has_usable_password():
                password_form = PasswordChangeForm(request.user, request.POST)
            else:
                password_form = SetPasswordForm(request.user, request.POST)
            if password_form.is_valid():
                password_form.save()
                update_session_auth_hash(request, request.user)
                if is_ajax:
                    return JsonResponse({'ok': True, 'mensaje': 'Contrasena actualizada.'})
                messages.success(request, 'Contrasena actualizada correctamente.')
                return redirect('perfil')
            if is_ajax:
                return JsonResponse({'ok': False, 'errors': password_form.errors})

        elif 'guardar_preferencias' in request.POST:
            preferencias_form = PreferenciasAlertasForm(request.POST, instance=preferencias)
            if preferencias_form.is_valid():
                pref = preferencias_form.save(commit=False)
                pref.usuario = request.user
                pref.save()
                PreferenciasService.invalidar_cache(request.user.id)
                if is_ajax:
                    return JsonResponse({'ok': True, 'mensaje': 'Preferencias de alertas actualizadas.'})
                messages.success(request, 'Preferencias de alertas actualizadas.')
                return redirect('perfil')
            if is_ajax:
                return JsonResponse({'ok': False, 'errors': preferencias_form.errors})

    # Conteos de notificaciones
    from notificaciones.models import Notificacion

    total_no_leidas = Notificacion.objects.filter(
        usuario=request.user, leida=False
    ).count()
    recuentos_modulos = {}
    for choice in Notificacion.Modulo.choices:
        recuentos_modulos[choice[0]] = Notificacion.objects.filter(
            usuario=request.user, leida=False, modulo=choice[0]
        ).count()

    return render(request, 'usuarios/perfil.html', {
        'perfil_form': perfil_form,
        'password_form': password_form,
        'preferencias_form': preferencias_form,
        'tab_activo': tab_activo,
        'total_no_leidas': total_no_leidas,
        'recuentos_modulos': recuentos_modulos,
        'notificaciones_modulo_choices': Notificacion.Modulo.choices,
        'foto_perfil': foto_de_perfil(request.user),
        'avatar_actual': avatar_de(request.user),
        'avatares': AVATARES,
    })


@login_required
@require_POST
@ratelimit(key='user', rate='30/m', block=True)
def cambiar_avatar_view(request):
    """Cambia el avatar del usuario por uno del pool ("" = automatico)."""
    try:
        avatar = cambiar_avatar(request.user, request.POST.get('avatar', ''))
    except ValueError as error:
        return JsonResponse({'ok': False, 'error': str(error)}, status=400)
    return JsonResponse({'ok': True, 'avatar': avatar})
