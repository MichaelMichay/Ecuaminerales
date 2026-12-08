"""Servidor ECUAMINERALES para Windows / PyInstaller.

Protección de producción:
- Nunca aplica migraciones automáticamente.
- No crea una base SQLite vacía si falta la base real.
- Conserva db.sqlite3 y media/ fuera del ejecutable.
- Detecta la IP de red solo al iniciar y crea un QR para la página pública.
"""

import json
import os
import sys
from pathlib import Path

from ecuaminerales.red_local import (
    obtener_ip_preferida,
    obtener_ips_lan,
    obtener_hosts_permitidos,
)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ecuaminerales.settings")

import django

django.setup()

from django.conf import settings
from django.core.wsgi import get_wsgi_application
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
from waitress import serve
import qrcode

application = get_wsgi_application()


def carpeta_instalacion():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def puerto_configurado():
    """Usar el mismo puerto que tiene configurado el launcher del servidor."""
    archivo = carpeta_instalacion() / "launcher_config.json"
    if archivo.is_file():
        try:
            datos = json.loads(archivo.read_text(encoding="utf-8"))
            puerto = int(datos.get("puerto", 8000))
            if 1 <= puerto <= 65535:
                return puerto
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            print("ADVERTENCIA: launcher_config.json no es válido; se usa el puerto 8000.")
    return 8000


def obtener_ip_local():
    return obtener_ip_preferida()


def comprobar_base_y_migraciones():
    """Comprueba la compatibilidad; NO modifica la estructura de datos."""
    ruta = Path(settings.DATABASES["default"]["NAME"])
    if not ruta.is_file():
        raise RuntimeError(
            "No se encontró la base de datos existente en: "
            f"{ruta}. El servidor no iniciará para evitar crear una base vacía."
        )

    conexion = connections["default"]
    ejecutor = MigrationExecutor(conexion)
    ejecutor.loader.check_consistent_history(conexion)
    pendientes = ejecutor.migration_plan(ejecutor.loader.graph.leaf_nodes())
    if pendientes:
        lista = ", ".join(
            f"{migracion.app_label}.{migracion.name}"
            for migracion, _ in pendientes[:12]
        )
        resto = " ..." if len(pendientes) > 12 else ""
        raise RuntimeError(
            f"Existen {len(pendientes)} migraciones pendientes ({lista}{resto}). "
            "No se han ejecutado. Pruebe primero las migraciones en una copia "
            "de la base de datos y obtenga autorización antes de aplicarlas "
            "a producción."
        )
    print(f"Base de datos localizada y compatible: {ruta}")


def generar_qr(url, abrir=False):
    """Intenta crear el QR, pero un fallo de la imagen NO detiene el servidor."""
    ruta = carpeta_instalacion() / "acceso_qr.png"
    qr = qrcode.QRCode(box_size=10, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    imagen = qr.make_image(fill_color="black", back_color="white")
    try:
        imagen.save(ruta)
    except OSError:
        from datetime import datetime
        ruta = carpeta_instalacion() / f"acceso_qr_{datetime.now():%Y%m%d_%H%M%S}.png"
        imagen.save(ruta)

    if abrir and hasattr(os, "startfile"):
        try:
            os.startfile(str(ruta))
        except OSError:
            pass
    return ruta


def registrar_error_inicio(mensaje):
    print(f"ERROR AL INICIAR ECUAMINERALES: {mensaje}", file=sys.stderr)
    try:
        (carpeta_instalacion() / "error_inicio_servidor.txt").write_text(
            str(mensaje), encoding="utf-8"
        )
    except OSError:
        pass


def main():
    try:
        comprobar_base_y_migraciones()
    except Exception as exc:
        registrar_error_inicio(exc)
        return 1

    # Detectar IP solo al iniciar. Si la PC cambia de red, reiniciar el servidor.
    ips_locales = obtener_ips_lan()
    ip = ips_locales[0] if ips_locales else None
    puerto = puerto_configurado()
    settings.ALLOWED_HOSTS = obtener_hosts_permitidos()

    # QR abre la página pública, no el formulario de inicio de sesión.
    url_publica_local = f"http://127.0.0.1:{puerto}/"
    url_login_local = f"http://127.0.0.1:{puerto}/sistema/"
    url_publica_red = f"http://{ip}:{puerto}/" if ip else None
    url_login_red = f"http://{ip}:{puerto}/sistema/" if ip else None

    ruta_qr = None
    if url_publica_red:
        try:
            ruta_qr = generar_qr(url_publica_red, abrir=True)
        except OSError as exc:
            print(f"ADVERTENCIA: No se pudo generar el QR: {exc}")

    print("=" * 64)
    print(" ECUMINERALES S.A. - SERVIDOR")
    print(f" Página pública desde esta PC: {url_publica_local}")
    print(f" Ingreso al sistema desde esta PC: {url_login_local}")
    if url_publica_red:
        print(f" Página pública desde la red: {url_publica_red}")
        print(f" Ingreso al sistema desde la red: {url_login_red}")
    else:
        print(" No se encontró una IP local privada; acceso solo desde esta PC.")
        print(" Conéctese a una red autorizada y reinicie el servidor.")
    if ruta_qr:
        print(f" Código QR de la página pública: {ruta_qr}")
    print(" La IP se detecta AL ARRANCAR; si cambia de red, reinicie.")
    print(" No cerrar el servidor mientras haya personas conectadas.")
    print(" No exponer el puerto a redes públicas o Internet.")
    print("=" * 64)

    serve(application, host="0.0.0.0", port=puerto, threads=8)
    return 0


if __name__ == "__main__":
    sys.exit(main())
