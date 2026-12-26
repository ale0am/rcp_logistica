import os
import sqlite3
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ORIGEN_DB = os.path.join(BASE_DIR, "rcp_logistica.db")
DESTINO_DIR = r"\\10.10.46.21\logistica\ODOO\ODOO\RECEPCIONES\02_Respaldos_BD"
LOG_FILE = os.path.join(BASE_DIR, "respaldo.log")


def ejecutar_respaldo():
    ahora = datetime.now().strftime("%Y-%m-%d_%H-%M")
    if not os.path.exists(ORIGEN_DB):
        raise FileNotFoundError(f"No se encontró la base de datos: {ORIGEN_DB}")

    os.makedirs(DESTINO_DIR, exist_ok=True)
    destino_db = os.path.join(DESTINO_DIR, f"rcp_logistica_{ahora}.db")

    src = sqlite3.connect(ORIGEN_DB, timeout=15)
    dst = sqlite3.connect(destino_db)
    src.backup(dst)
    dst.close()
    src.close()

    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{ahora}] OK -> {destino_db}\n")
    print(f"Respaldo RCP LOGISTICA completado: {destino_db}")


if __name__ == "__main__":
    try:
        ejecutar_respaldo()
    except Exception as e:
        ahora = datetime.now().strftime("%Y-%m-%d_%H-%M")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{ahora}] ERROR -> {e}\n")
        print(f"ERROR en respaldo: {e}")
        raise SystemExit(1)
