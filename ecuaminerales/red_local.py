"""Detección de direcciones IPv4 de red local para ECUAMINERALES.

No realiza solicitudes HTTP ni usa servicios externos. Los sockets UDP se
conectan para consultar la ruta local del sistema, sin enviar paquetes.
"""
import ipaddress
import socket

_RANGOS = tuple(ipaddress.ip_network(r) for r in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"
))


def _lan(ip):
    try:
        valor = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return valor.version == 4 and any(valor in rango for rango in _RANGOS)


def obtener_ips_lan():
    """Lista estable de IPs LAN visibles desde esta computadora, sin comodines."""
    encontrados = []

    def agregar(ip):
        if _lan(ip) and ip not in encontrados:
            encontrados.append(ip)

    # Se elige la interfaz con la ruta activa; la operación UDP no envía datos.
    for destino in ("192.0.2.1", "1.1.1.1", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((destino, 80))
                agregar(s.getsockname()[0])
        except OSError:
            continue

    # Permite encontrar otra interfaz local si el PC tiene Wi-Fi y Ethernet.
    try:
        for dato in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            agregar(dato[4][0])
    except OSError:
        pass
    return encontrados


def obtener_ip_preferida():
    direcciones = obtener_ips_lan()
    return direcciones[0] if direcciones else "127.0.0.1"


def obtener_hosts_permitidos():
    """Nunca usa '*': admite localhost, el nombre local y las IPs de la PC."""
    fijos = ["127.0.0.1", "localhost", "[::1]"]
    nombre = socket.gethostname().strip().lower()
    if nombre and nombre not in fijos:
        fijos.append(nombre)
    return fijos + [ip for ip in obtener_ips_lan() if ip not in fijos]
