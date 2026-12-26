import re

from pypdf import PdfReader


INVOICE_NUMBER_PATTERN = re.compile(r"\bFACTURA\s*:\s*([A-Z0-9-]+)", re.IGNORECASE)
INVOICE_LINE_PATTERN = re.compile(
    r"^\s*\d+\s+([A-Z0-9][A-Z0-9._/-]*)\s+(.+?)\s+(\d+)\s+[\d.,]+\s+[\d.,]+\s*$"
)


def parsear_factura_consorcio(file_stream):
    """Extrae numero de factura, SKU, descripcion y cantidades de un PDF de Consorcio."""
    reader = PdfReader(file_stream)
    if reader.is_encrypted:
        raise ValueError("El PDF está protegido con contraseña y no se puede procesar.")

    texto = "\n".join(
        page.extract_text(extraction_mode="layout") or ""
        for page in reader.pages
    )
    if not texto.strip():
        raise ValueError(
            "El PDF no contiene texto seleccionable. Los PDF escaneados como imagen "
            "requieren reconocimiento OCR."
        )

    if "CONSORCIO LUX" not in texto.upper():
        raise ValueError("El PDF no parece ser una factura de CONSORCIO LUX.")

    coincidencia = INVOICE_NUMBER_PATTERN.search(texto)
    if not coincidencia:
        raise ValueError("No se encontró el número de factura en el PDF.")

    lineas_por_sku = {}
    for linea in texto.splitlines():
        fila = INVOICE_LINE_PATTERN.match(linea)
        if not fila:
            continue

        sku, descripcion, cantidad = fila.groups()
        cantidad = int(cantidad)
        if cantidad < 1:
            continue
        if sku in lineas_por_sku:
            lineas_por_sku[sku]["cantidad"] += cantidad
        else:
            lineas_por_sku[sku] = {
                "sku": sku,
                "descripcion": " ".join(descripcion.split()),
                "cantidad": cantidad,
            }

    if not lineas_por_sku:
        raise ValueError(
            "No se pudieron leer los productos de la factura. Verifica que el PDF "
            "use el formato de factura de Consorcio Lux."
        )

    return coincidencia.group(1), list(lineas_por_sku.values())
