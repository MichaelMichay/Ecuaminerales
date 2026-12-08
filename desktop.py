"""Cliente de escritorio ECUAMINERALES (también admite la PC servidor).

Las PCs clientes solo se conectan; nunca crean un servidor ni una base local.
Cerrar la ventana no detiene el servidor que usan otros trabajadores.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

import requests
import webview


def carpeta_instalacion():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def cargar_config():
    archivo = carpeta_instalacion() / "launcher_config.json"
    if not archivo.is_file():
        raise FileNotFoundError(
            f"Falta {archivo}. Abra primero ECUMINERALES_LAUNCHER.exe "
            "y guarde la configuración."
        )
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    ip = str(datos["ip"]).strip()
    puerto = int(datos["puerto"])
    if not ip or not (1 <= puerto <= 65535):
        raise ValueError("IP o puerto inválidos en launcher_config.json.")
    return ip, puerto


def servidor_activo(url):
    try:
        respuesta = requests.get(
            f"{url}/sistema/", timeout=3, allow_redirects=False)
        return 200 <= respuesta.status_code < 400
    except requests.RequestException:
        return False


def iniciar_servidor_si_corresponde(ip, url):
    if ip not in ("127.0.0.1", "localhost", "::1"):
        return None  # PC cliente: no levantar un servidor.
    if servidor_activo(url):
        return None  # Ya funciona el servidor local.

    carpeta = carpeta_instalacion()
    if getattr(sys, "frozen", False):
        servidor_exe = carpeta / "ECUMINERALES_SERVER.exe"
        if not servidor_exe.is_file():
            raise FileNotFoundError(
                f"No se encontró {servidor_exe}. "
                "En la PC servidor deben instalarse los tres ejecutables."
            )
        comando = [str(servidor_exe)]
    else:
        comando = [sys.executable, str(carpeta / "server.py")]

    # Mostrar la consola del servidor para leer errores; la ventana del Desktop
    # no debe controlar la vida de un servidor compartido con otros usuarios.
    opciones = {"cwd": str(carpeta)}
    if os.name == "nt":
        opciones["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    return subprocess.Popen(comando, **opciones)


def esperar_servidor(url, intentos=20):
    for _ in range(intentos):
        if servidor_activo(url):
            return True
        time.sleep(1)
    return False


def mostrar_error(mensaje):
    raiz = tk.Tk()
    raiz.withdraw()
    messagebox.showerror("ECUAMINERALES", mensaje)
    raiz.destroy()


def main():
    try:
        ip, puerto = cargar_config()
        url = f"http://{ip}:{puerto}"
        iniciar_servidor_si_corresponde(ip, url)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        mostrar_error(str(exc))
        return 1

    if not esperar_servidor(url):
        mostrar_error(
            f"No se pudo conectar al servidor en {url}.\n\n"
            "Compruebe que la PC servidor esté encendida, que la IP sea "
            "correcta y que el puerto esté permitido en la red.\n"
            "En la PC servidor revise error_inicio_servidor.txt si existe."
        )
        return 1

    webview.create_window(
        "ECUMINERALES S.A.",
        f"{url.rstrip('/')}/",
        width=1400,
        height=900,
        min_size=(1200, 700),
    )

    webview.start()

    # No terminar el proceso del servidor:
    # puede tener clientes conectados.
    return 0


if __name__ == "__main__":
    sys.exit(main())
