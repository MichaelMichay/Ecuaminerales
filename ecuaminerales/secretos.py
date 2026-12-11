"""Clave de firma privada e independiente de cada instalacion."""
import hashlib
import os
from pathlib import Path
import secrets


def ruta_clave(base_dir):
    base = Path(base_dir).resolve()
    alternativa = os.environ.get("ECUMINERALES_SECRET_KEY_FILE")
    if alternativa:
        ruta = Path(alternativa).expanduser()
        if not ruta.is_absolute():
            raise RuntimeError("ECUMINERALES_SECRET_KEY_FILE debe ser una ruta absoluta.")
    else:
        local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
        identificador = hashlib.sha256(os.path.normcase(str(base)).encode("utf-8")).hexdigest()
        ruta = local / "ECUMINERALES" / "secretos" / identificador / "django.key"
    ruta = ruta.resolve()
    if ruta.is_relative_to(base):
        raise RuntimeError("La clave debe almacenarse fuera del directorio de la aplicacion.")
    return ruta


def cargar_clave_secreta(base_dir):
    ruta = ruta_clave(base_dir)
    try:
        clave = ruta.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        raise RuntimeError("No se pudo leer la clave privada de esta instalacion. Revise su aprovisionamiento.") from None
    if len(clave) < 50 or len(set(clave)) < 5 or clave.startswith("django-insecure-") or any(c.isspace() for c in clave):
        raise RuntimeError("La clave privada no cumple los requisitos de configuracion.")
    return clave


def inicializar_clave(base_dir):
    """Aprovisionamiento explicito; nunca sustituye una clave existente."""
    ruta = ruta_clave(base_dir)
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        cargar_clave_secreta(base_dir)
        return False
    with os.fdopen(fd, "w", encoding="ascii") as archivo:
        archivo.write(secrets.token_urlsafe(64) + "\n")
    cargar_clave_secreta(base_dir)
    return True
