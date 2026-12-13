"""Acceso exclusivo según los roles existentes en ECUMINERALES."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden

ROL_OPERADOR = 'Locomotora'
ROL_ADMINISTRADOR = 'Administrador'


def rol_usuario(usuario):
    return getattr(getattr(usuario, 'rol', None), 'nombre_rol', None)


def usuario_habilitado(usuario):
    return usuario.is_active and getattr(usuario, 'estado', True)


def acceso_operador(vista):
    """Solo operadores activos pueden gestionar sus propios registros."""
    @login_required
    @wraps(vista)
    def decorada(request, *args, **kwargs):
        if not usuario_habilitado(request.user) or rol_usuario(request.user) != ROL_OPERADOR:
            return HttpResponseForbidden('Acceso exclusivo del operador de locomotora.')
        return vista(request, *args, **kwargs)
    return decorada


def acceso_administrador(vista):
    """Administrador activo o superusuario activo."""
    @login_required
    @wraps(vista)
    def decorada(request, *args, **kwargs):
        usuario = request.user
        if not usuario_habilitado(usuario) or not (usuario.is_superuser or rol_usuario(usuario) == ROL_ADMINISTRADOR):
            return HttpResponseForbidden('Acceso exclusivo del administrador.')
        return vista(request, *args, **kwargs)
    return decorada

ROL_ENCARGADO = 'Encargado'


def puede_administrar(usuario):
    return usuario_habilitado(usuario) and (usuario.is_superuser or rol_usuario(usuario) == ROL_ADMINISTRADOR)


def acceso_revision(vista):
    """Administrador o encargado autorizado; el operador no puede validar."""
    @login_required
    @wraps(vista)
    def decorada(request, *args, **kwargs):
        usuario = request.user
        if not usuario_habilitado(usuario) or not (puede_administrar(usuario) or rol_usuario(usuario) == ROL_ENCARGADO):
            return HttpResponseForbidden('Acceso exclusivo del encargado o administrador.')
        return vista(request, *args, **kwargs)
    return decorada
