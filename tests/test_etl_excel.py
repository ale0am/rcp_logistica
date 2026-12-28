import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from etl_excel import importar_maestro, importar_promociones


class ImportarMaestroTests(unittest.TestCase):
    def crear_excel(self, hojas):
        archivo = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
        archivo.close()
        self.addCleanup(Path(archivo.name).unlink, missing_ok=True)
        with pd.ExcelWriter(archivo.name, engine="openpyxl") as writer:
            for nombre, datos in hojas.items():
                pd.DataFrame(datos).to_excel(writer, sheet_name=nombre, index=False)
        return archivo.name

    def crear_base_productos(self, directorio):
        ruta_db = Path(directorio) / "productos.db"
        conn = sqlite3.connect(ruta_db)
        try:
            conn.execute("""
                CREATE TABLE productos (
                    sku TEXT PRIMARY KEY,
                    codigo_barras TEXT,
                    codigo_qr TEXT,
                    marca TEXT,
                    descripcion TEXT,
                    inv_disponible INTEGER
                )
            """)
        finally:
            conn.close()
        return ruta_db

    def crear_base_promociones(self, directorio):
        ruta_db = Path(directorio) / "promociones.db"
        conn = sqlite3.connect(ruta_db)
        try:
            conn.execute("""
                CREATE TABLE promociones (
                    sku TEXT PRIMARY KEY,
                    descripcion TEXT,
                    precio_promo REAL
                )
            """)
            conn.execute("INSERT INTO promociones VALUES (?, ?, ?)", ("SKU-OLD", "Anterior", 1.0))
        finally:
            conn.close()
        return ruta_db

    def test_importa_sheet1_con_encabezados_variables_y_columnas_extra(self):
        archivo = self.crear_excel({
            "Sheet1": {
                "Índice": [0],
                "MARCA": ["Marca nueva"],
                "CÓDIGO DE BARRAS": ["001234"],
                "Código QR": ["QR-1"],
                "Internal Reference": ["SKU-1"],
                "Name": ["Producto"],
                "Cantidad Disponible": ["7"],
                "Nuevo código alternativo": ["ALT-1"],
            }
        })

        with tempfile.TemporaryDirectory() as directorio:
            ruta_db = self.crear_base_productos(directorio)
            with patch("etl_excel.get_db", side_effect=lambda: sqlite3.connect(ruta_db)):
                with open(archivo, "rb") as stream:
                    importados = importar_maestro(stream)

            conn = sqlite3.connect(ruta_db)
            try:
                producto = conn.execute("""
                    SELECT sku, codigo_barras, codigo_qr, marca, descripcion, inv_disponible
                    FROM productos WHERE sku = ?
                """, ("SKU-1",)).fetchone()
            finally:
                conn.close()

        self.assertEqual(importados, 1)
        self.assertEqual(producto, ("SKU-1", "001234", "QR-1", "Marca nueva", "Producto", 7))

    def test_error_claro_si_no_hay_hoja_con_referencia_interna(self):
        archivo = self.crear_excel({
            "Sheet1": {"Código": ["SKU-1"], "Name": ["Producto"]}
        })
        with open(archivo, "rb") as stream:
            with self.assertRaisesRegex(ValueError, "Internal Reference"):
                importar_maestro(stream)

    def test_importa_promociones_desde_hoja_con_otro_nombre(self):
        archivo = self.crear_excel({
            "Sheet1": {
                "Código": ["SKU-1", ""],
                "Descripción": ["Producto en oferta", "Sin código"],
                "Precio especial": ["12.50", "5.00"],
                "Código promocional nuevo": ["PROMO-1", "PROMO-2"],
            }
        })

        with tempfile.TemporaryDirectory() as directorio:
            ruta_db = self.crear_base_promociones(directorio)
            with patch("etl_excel.get_db", side_effect=lambda: sqlite3.connect(ruta_db)):
                with open(archivo, "rb") as stream:
                    importadas = importar_promociones(stream)

            conn = sqlite3.connect(ruta_db)
            try:
                promociones = conn.execute("""
                    SELECT sku, descripcion, precio_promo FROM promociones
                    ORDER BY sku
                """).fetchall()
            finally:
                conn.close()

        self.assertEqual(importadas, 1)
        self.assertEqual(promociones, [("SKU-1", "Producto en oferta", 12.5)])


if __name__ == "__main__":
    unittest.main()
