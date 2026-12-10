"""Presentación y orden de nombres en el módulo administrativo."""
from django.db.models import Value
from django.db.models.functions import Lower, NullIf, Replace, Trim


def nombre_trabajador(usuario):
    nombre = " ".join(
        f"{usuario.last_name or ''} {usuario.first_name or ''}".split()
    )
    return (nombre or usuario.username).upper()


def clave_nombre(campo):
    # SQLite Lower no transforma todas las letras Unicode.
    expresion = Lower(Trim(campo))
    for origen, destino in (
        ('á', 'a'), ('Á', 'a'), ('é', 'e'), ('É', 'e'),
        ('í', 'i'), ('Í', 'i'), ('ó', 'o'), ('Ó', 'o'),
        ('ú', 'u'), ('Ú', 'u'), ('ü', 'u'), ('Ü', 'u'),
        ('ñ', 'n~'), ('Ñ', 'n~'),
    ):
        expresion = Replace(expresion, Value(origen), Value(destino))
    return NullIf(expresion, Value('')).asc(nulls_last=True)


def orden_trabajadores(prefijo=''):
    return (clave_nombre(prefijo + 'last_name'),
            clave_nombre(prefijo + 'first_name'))
