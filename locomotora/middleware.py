"""Aislamiento exclusivo del operador, sin restringir al Encargado."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .permisos import ROL_OPERADOR, rol_usuario, usuario_habilitado


class AccesoLocomotoraMiddleware:
    """Conserva los permisos actuales de los demás roles."""

    PERMITIDAS = {'panel', 'editar', 'eliminar', 'salir', 'checklist', 'checklist_nuevo', 'checklist_detalle'}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        usuario = request.user
        if not usuario.is_authenticated:
            return None
        rol = rol_usuario(usuario)
        ruta = request.resolver_match
        # Rol obsoleto de V2: no otorgar acceso hasta reasignar la cuenta.
        if rol == 'EncargadoLocomotora':
            if ruta.view_name in {'logout', 'locomotora:salir'}:
                return None
            raise PermissionDenied('Rol anterior. Solicita la reasignación de tu cuenta.')
        if rol != ROL_OPERADOR:
            return None
        if not usuario_habilitado(usuario):
            raise PermissionDenied('Cuenta no habilitada.')
        if ruta.namespace == 'locomotora' and ruta.url_name in self.PERMITIDAS:
            return None
        if (request.path_info == '/' or ruta.view_name in {'login', 'dashboard'}) and request.method in {'GET', 'HEAD'}:
            return redirect('locomotora:panel')
        # Únicamente ingresos propios, reclamos y aceptación/impugnación propia.
        rutas_personales = {
            'mis_ingresos': {'GET', 'HEAD'},
            'guardias_presentar_reclamo': {'GET', 'HEAD', 'POST'},
            'aceptar_liquidacion': {'POST'},
            'impugnar_liquidacion': {'POST'},
        }
        if request.method in rutas_personales.get(ruta.view_name, set()):
            return None
        raise PermissionDenied('Tu cuenta tiene acceso exclusivo a locomotora e ingresos propios.')
