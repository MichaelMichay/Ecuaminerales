from django.contrib.auth.backends import ModelBackend


class EstadoUsuarioBackend(ModelBackend):
    """Exige los dos estados activos, también al recuperar sesiones."""

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and bool(user.estado)
