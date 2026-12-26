import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "rcp_logistica.db")


def get_db():
    conn = sqlite3.connect(DB_NAME, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS productos (
        sku TEXT PRIMARY KEY,
        codigo_barras TEXT,
        codigo_qr TEXT,
        marca TEXT,
        descripcion TEXT,
        inv_disponible INTEGER DEFAULT 0,
        precio_venta REAL DEFAULT 0.0,
        consignatario TEXT
    )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_barras ON productos(codigo_barras)")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS promociones (
        sku TEXT PRIMARY KEY,
        descripcion TEXT,
        precio_promo REAL
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS recepciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_factura TEXT UNIQUE NOT NULL,
        proveedor TEXT,
        tipo_proveedor TEXT,
        fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        estado TEXT DEFAULT 'EN_PROCESO'
    )
    """)

    columnas_recepciones = {
        row["name"] for row in cursor.execute("PRAGMA table_info(recepciones)")
    }
    if "tipo_proveedor" not in columnas_recepciones:
        cursor.execute("ALTER TABLE recepciones ADD COLUMN tipo_proveedor TEXT")
        cursor.execute("""
            UPDATE recepciones
            SET tipo_proveedor = CASE
                WHEN UPPER(COALESCE(proveedor, '')) LIKE '%CONSORCIO LUX%' THEN 'CONSORCIO'
                WHEN UPPER(COALESCE(proveedor, '')) = 'FRIHOGAR' THEN 'FRIHOGAR'
                ELSE NULL
            END
        """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS detalle_recepcion (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recepcion_id INTEGER NOT NULL,
        codigo_escaneado TEXT,
        sku TEXT NOT NULL,
        cantidad_recibida INTEGER NOT NULL DEFAULT 1,
        cantidad_facturada INTEGER,
        FOREIGN KEY (recepcion_id) REFERENCES recepciones(id),
        UNIQUE(recepcion_id, sku)
    )
    """)

    columnas_detalle = {
        row["name"] for row in cursor.execute("PRAGMA table_info(detalle_recepcion)")
    }
    if "cantidad_facturada" not in columnas_detalle:
        cursor.execute("ALTER TABLE detalle_recepcion ADD COLUMN cantidad_facturada INTEGER")

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Base de datos RCP LOGISTICA inicializada en: {DB_NAME}")
