import tempfile
import unittest
from pathlib import Path

import database

_test_database = tempfile.TemporaryDirectory()
database.DB_NAME = str(Path(_test_database.name) / "test_recepciones.db")

from app import app


class RecepcionesHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config["TESTING"] = True

    def setUp(self):
        self.client = app.test_client()
        conn = database.get_db()
        try:
            with conn:
                conn.execute("DELETE FROM detalle_recepcion")
                conn.execute("DELETE FROM recepciones")
                cursor = conn.execute("""
                    INSERT INTO recepciones (numero_factura, proveedor, tipo_proveedor)
                    VALUES (?, ?, ?)
                """, ("FAC-1", "Proveedor original", "FRIHOGAR"))
                self.recepcion_id = cursor.lastrowid
                conn.execute("""
                    INSERT INTO detalle_recepcion
                        (recepcion_id, codigo_escaneado, sku, cantidad_recibida)
                    VALUES (?, ?, ?, ?)
                """, (self.recepcion_id, "BARRA-1", "SKU-1", 2))
        finally:
            conn.close()

    def test_edita_numero_y_proveedor_sin_tocar_detalles(self):
        response = self.client.post(
            f"/recepcion/{self.recepcion_id}/editar",
            data={"numero_factura": "FAC-2", "proveedor": "Proveedor nuevo"}
        )

        conn = database.get_db()
        try:
            recepcion = conn.execute(
                "SELECT numero_factura, proveedor FROM recepciones WHERE id = ?",
                (self.recepcion_id,)
            ).fetchone()
            detalles = conn.execute(
                "SELECT COUNT(*) FROM detalle_recepcion WHERE recepcion_id = ?",
                (self.recepcion_id,)
            ).fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(tuple(recepcion), ("FAC-2", "Proveedor nuevo"))
        self.assertEqual(detalles, 1)

    def test_numero_duplicado_no_modifica_la_factura(self):
        conn = database.get_db()
        try:
            with conn:
                conn.execute("""
                    INSERT INTO recepciones (numero_factura, proveedor)
                    VALUES (?, ?)
                """, ("FAC-EXISTENTE", "Otro proveedor"))
        finally:
            conn.close()

        response = self.client.post(
            f"/recepcion/{self.recepcion_id}/editar",
            data={"numero_factura": "FAC-EXISTENTE", "proveedor": "Proveedor nuevo"},
            follow_redirects=True
        )

        conn = database.get_db()
        try:
            recepcion = conn.execute(
                "SELECT numero_factura, proveedor FROM recepciones WHERE id = ?",
                (self.recepcion_id,)
            ).fetchone()
        finally:
            conn.close()

        self.assertIn(b"Ya existe una factura", response.data)
        self.assertEqual(tuple(recepcion), ("FAC-1", "Proveedor original"))

    def test_eliminar_borra_factura_y_detalles_asociados(self):
        response = self.client.post(f"/recepcion/{self.recepcion_id}/eliminar")

        conn = database.get_db()
        try:
            facturas = conn.execute(
                "SELECT COUNT(*) FROM recepciones WHERE id = ?", (self.recepcion_id,)
            ).fetchone()[0]
            detalles = conn.execute(
                "SELECT COUNT(*) FROM detalle_recepcion WHERE recepcion_id = ?",
                (self.recepcion_id,)
            ).fetchone()[0]
        finally:
            conn.close()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(facturas, 0)
        self.assertEqual(detalles, 0)

    def test_historial_administra_en_linea_sin_modal(self):
        response = self.client.get("/")

        self.assertIn(b'aria-label="Editar o eliminar facturas"', response.data)
        self.assertIn("✎".encode("utf-8"), response.data)
        self.assertIn(b"campo-edicion-factura", response.data)
        self.assertIn(b"control-eliminacion", response.data)
        self.assertNotIn(b"data-bs-toggle=\"modal\"", response.data)


if __name__ == "__main__":
    unittest.main()
