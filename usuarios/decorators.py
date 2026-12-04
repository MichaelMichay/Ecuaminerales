
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def rol_requerido(roles_permitidos):
    """
    Permite acceder únicamente a usuarios con los roles indicados.

    Los usuarios sin iniciar sesión serán enviados al login.
    Los usuarios sin autorización recibirán HTTP 403.
    """

    def decorator(view_func):

        @login_required
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):

            usuario = request.user

            rol = getattr(usuario, 'rol', None)

            nombre_rol = (
                rol.nombre_rol
                if rol is not None
                else None
            )

            if nombre_rol in roles_permitidos:
                return view_func(request, *args, **kwargs)

            raise PermissionDenied(
                'No tiene permisos para acceder a esta sección.'
            )

        return wrapper

    return decorator
