from uuid import uuid4

from django.conf import settings
from django.db import models, router, transaction
from django.utils.crypto import salted_hmac
from django.contrib.auth.models import AbstractUser


class Rol(models.Model):
    nombre_rol = models.CharField(max_length=100)

    def __str__(self):
        return self.nombre_rol


class Usuario(AbstractUser):
    cedula = models.CharField(max_length=10, unique=True)
    telefono = models.CharField(max_length=15)
    estado = models.BooleanField(default=True)
    version_sesion = models.CharField(max_length=32, blank=True, default="", editable=False)

    rol = models.ForeignKey(
        Rol,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    fecha_registro = models.DateTimeField(auto_now_add=True)

    def save(self, *, force_insert=False, force_update=False, using=None, update_fields=None):
        # Solo rotar al persistir un cambio de estado; nunca al editar el perfil.
        campos = None if update_fields is None else set(update_fields)
        using = using or router.db_for_write(type(self), instance=self)
        if self._state.adding or (campos is not None and not campos.intersection({'estado', 'is_active'})):
            return super().save(force_insert=force_insert, force_update=force_update,
                                using=using, update_fields=campos)
        with transaction.atomic(using=using):
            anterior = (type(self)._base_manager.using(using).select_for_update()
                        .filter(pk=self.pk).values('estado', 'is_active', 'version_sesion').first())
            if anterior is not None:
                self.version_sesion = anterior['version_sesion']
                if any((campos is None or campo in campos) and getattr(self, campo) != anterior[campo]
                       for campo in ('estado', 'is_active')):
                    self.version_sesion = uuid4().hex
                    if campos is not None:
                        campos.add('version_sesion')
            return super().save(force_insert=force_insert, force_update=force_update,
                                using=using, update_fields=campos)

    def _hash_version_sesion(self, secret=None):
        return salted_hmac(
            'usuarios.Usuario.version_sesion',
            f'{self.password}:{self.version_sesion}',
            secret=secret, algorithm='sha256',
        ).hexdigest()

    def get_session_auth_hash(self):
        if not self.version_sesion:
            return super().get_session_auth_hash()
        return self._hash_version_sesion()

    def get_session_auth_fallback_hash(self):
        if not self.version_sesion:
            yield from super().get_session_auth_fallback_hash()
        else:
            for secret in settings.SECRET_KEY_FALLBACKS:
                yield self._hash_version_sesion(secret)

    def __str__(self):
     nombre_completo = f"{self.first_name} {self.last_name}".strip()

     if nombre_completo:
        return nombre_completo

     return self.username