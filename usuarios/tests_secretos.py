import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from ecuaminerales.secretos import cargar_clave_secreta, inicializar_clave, ruta_clave


class ClaveLocalTests(SimpleTestCase):
    def setUp(self):
        self.temporal = TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.raiz = Path(self.temporal.name)
        self.base = self.raiz / "app"
        self.base.mkdir()
        entorno = patch.dict(os.environ, {"LOCALAPPDATA": str(self.raiz / "perfil")}, clear=True)
        entorno.start()
        self.addCleanup(entorno.stop)

    def test_creacion_y_persistencia(self):
        self.assertTrue(inicializar_clave(self.base))
        original = cargar_clave_secreta(self.base)
        self.assertGreaterEqual(len(original), 50)
        self.assertFalse(inicializar_clave(self.base))
        self.assertEqual(cargar_clave_secreta(self.base), original)

    def test_instalaciones_independientes(self):
        otra = self.raiz / "otra_app"
        otra.mkdir()
        inicializar_clave(self.base)
        inicializar_clave(otra)
        self.assertNotEqual(ruta_clave(self.base), ruta_clave(otra))
        self.assertNotEqual(cargar_clave_secreta(self.base), cargar_clave_secreta(otra))

    def test_clave_ausente_no_se_crea_al_cargar(self):
        with self.assertRaises(RuntimeError):
            cargar_clave_secreta(self.base)
        self.assertFalse(ruta_clave(self.base).exists())

    def test_clave_invalida_no_se_sustituye(self):
        ruta = ruta_clave(self.base)
        ruta.parent.mkdir(parents=True)
        ruta.write_text("invalida", encoding="ascii")
        with self.assertRaises(RuntimeError):
            inicializar_clave(self.base)
        self.assertEqual(ruta.read_text(encoding="ascii"), "invalida")

    def test_ruta_explicita_fuera_de_proyecto(self):
        ruta = self.raiz / "externa" / "django.key"
        with patch.dict(os.environ, {"ECUMINERALES_SECRET_KEY_FILE": str(ruta)}):
            self.assertTrue(inicializar_clave(self.base))
            self.assertEqual(ruta_clave(self.base), ruta)

    def test_rechaza_ruta_dentro_de_proyecto(self):
        with patch.dict(os.environ, {"ECUMINERALES_SECRET_KEY_FILE": str(self.base / "django.key")}):
            with self.assertRaises(RuntimeError):
                inicializar_clave(self.base)
