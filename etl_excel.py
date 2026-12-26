import io

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

from database import get_db


def limpiar_texto(val):
    if pd.isna(val):
        return ""
    txt = str(val).strip()
    return "" if txt.lower() == "nan" else txt


def limpiar_numero(val):
    if pd.isna(val) or str(val).strip().upper() == "#N/A":
        return 0.0
    if isinstance(val, str):
        val = val.replace(",", ".").strip()
    try:
        return float(val)
    except ValueError:
        return 0.0


def importar_maestro(file_stream):
    """Importa la hoja MAESTRO desde memoria sin guardar el Excel en disco."""
    df = pd.read_excel(file_stream, sheet_name="MAESTRO", dtype=str)
    conn = get_db()
    cursor = conn.cursor()

    registros = []
    for _, row in df.iterrows():
        sku = limpiar_texto(row.get("Internal Reference"))
        if not sku:
            continue
        barras = limpiar_texto(row.get("Código de barras"))
        qr = limpiar_texto(row.get("Código QR"))
        marca = limpiar_texto(row.get("Marca"))
        nombre = limpiar_texto(row.get("Name"))
        cant = int(limpiar_numero(row.get("Cantidad Disponible", 0)))
        registros.append((sku, barras, qr, marca, nombre, cant))

    cursor.executemany("""
    INSERT INTO productos (sku, codigo_barras, codigo_qr, marca, descripcion, inv_disponible)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(sku) DO UPDATE SET
        codigo_barras = COALESCE(NULLIF(excluded.codigo_barras, ''), productos.codigo_barras),
        codigo_qr = COALESCE(NULLIF(excluded.codigo_qr, ''), productos.codigo_qr),
        marca = COALESCE(NULLIF(excluded.marca, ''), productos.marca),
        descripcion = COALESCE(NULLIF(excluded.descripcion, ''), productos.descripcion),
        inv_disponible = excluded.inv_disponible
    """, registros)

    conn.commit()
    conn.close()
    return len(registros)


def importar_promociones(file_stream):
    """Importa la hoja PROMOCIONES desde memoria sin guardar el Excel en disco."""
    xls = pd.ExcelFile(file_stream)
    if "PROMOCIONES" not in xls.sheet_names:
        raise ValueError("El archivo debe contener una hoja llamada PROMOCIONES.")

    df_promo = pd.read_excel(xls, sheet_name="PROMOCIONES", dtype=str)
    cols_precio = [c for c in df_promo.columns if "PRECIO" in str(c).upper()]
    if "CODIGO" not in df_promo.columns or not cols_precio:
        raise ValueError("La hoja PROMOCIONES debe incluir las columnas CODIGO y PRECIO.")

    col_precio = cols_precio[0]
    promos = []
    for _, row in df_promo.iterrows():
        sku = limpiar_texto(row.get("CODIGO"))
        if not sku:
            continue
        desc = limpiar_texto(row.get("DESCRIPCION"))
        p_promo = limpiar_numero(row.get(col_precio, 0))
        promos.append((sku, desc, p_promo))

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM promociones")
    cursor.executemany("INSERT OR REPLACE INTO promociones VALUES (?, ?, ?)", promos)
    conn.commit()
    conn.close()
    return len(promos)


def exportar_cuadro_analisis(recepcion_id):
    """Genera el Excel en memoria (RAM) para descargarlo directo en Descargas del usuario."""
    conn = get_db()
    rec = conn.execute("SELECT * FROM recepciones WHERE id = ?", (recepcion_id,)).fetchone()
    if not rec:
        conn.close()
        return None, None

    items = conn.execute("""
        SELECT
            d.sku,
            d.cantidad_recibida AS registro,
            d.cantidad_facturada AS factura,
            COALESCE(p.marca, 'SIN MARCA') AS marca,
            COALESCE(p.descripcion, 'PRODUCTO NO ENCONTRADO') AS descripcion,
            COALESCE(p.inv_disponible, 0) AS inv,
            COALESCE(p.precio_venta, 0) AS p_venta,
            pr.precio_promo AS p_promo
        FROM detalle_recepcion d
        LEFT JOIN productos p ON d.sku = p.sku
        LEFT JOIN promociones pr ON d.sku = pr.sku
        WHERE d.recepcion_id = ?
        ORDER BY d.id ASC
    """, (recepcion_id,)).fetchall()
    conn.close()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = str(rec["numero_factura"])[:31]

    fill_amarillo = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
    fill_azul = PatternFill(start_color="00B0F0", end_color="00B0F0", fill_type="solid")
    font_bold = Font(bold=True)

    ws["A1"] = f"RCP LOGISTICA | FACTURA: {rec['numero_factura']} | PROVEEDOR: {rec['proveedor'] or 'N/A'}"
    ws["A1"].font = font_bold

    headers = [
        "MARCA", "CODIGO", "DESCRIPCION", "FACTURA", "REGISTRO",
        "INV", "DIF", "P/VENTA", "P.E", "DESTINO", "VALIDACION"
    ]
    ws.append(headers)
    for col in range(1, len(headers) + 1):
        cell = ws.cell(row=2, column=col)
        cell.fill = fill_amarillo
        cell.font = font_bold
        cell.alignment = Alignment(horizontal="center")

    row_idx = 3
    for item in items:
        dif = item["inv"] - item["registro"]
        destino = "EXHIBIR" if dif <= 0 else "REPOSICION"
        color_fila = fill_amarillo if dif <= 0 else fill_azul
        precio_promo = item["p_promo"] if item["p_promo"] is not None else "N/A"
        if item["factura"] is None:
            validacion = "MANUAL"
        elif item["registro"] == item["factura"]:
            validacion = "VALIDADO"
        elif item["registro"] < item["factura"]:
            validacion = "PENDIENTE"
        else:
            validacion = "EXCESO"

        ws.append([
            item["marca"],
            item["sku"],
            item["descripcion"],
            item["factura"] if item["factura"] is not None else "N/A",
            item["registro"],
            item["inv"],
            dif,
            item["p_venta"],
            precio_promo,
            destino,
            validacion
        ])

        ws.cell(row=row_idx, column=2).fill = color_fila
        ws.cell(row=row_idx, column=7).fill = color_fila
        ws.cell(row=row_idx, column=10).fill = color_fila
        if validacion == "VALIDADO":
            ws.cell(row=row_idx, column=11).fill = PatternFill(
                start_color="C6EFCE", end_color="C6EFCE", fill_type="solid"
            )
        elif validacion == "PENDIENTE":
            ws.cell(row=row_idx, column=11).fill = PatternFill(
                start_color="FFEB9C", end_color="FFEB9C", fill_type="solid"
            )
        elif validacion == "EXCESO":
            ws.cell(row=row_idx, column=11).fill = PatternFill(
                start_color="FFC7CE", end_color="FFC7CE", fill_type="solid"
            )
        row_idx += 1

    row_idx += 1
    ws.cell(row=row_idx, column=1).fill = fill_amarillo
    ws.cell(row=row_idx, column=2, value="EXHIBIR (Stock previo en 0)")
    ws.cell(row=row_idx + 1, column=1).fill = fill_azul
    ws.cell(row=row_idx + 1, column=2, value="REPOSICION (Stock previo mayor o igual a 1)")

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer, rec["numero_factura"]
