import io
import os
import sqlite3

from flask import Flask, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_socketio import SocketIO, join_room
from pypdf.errors import PdfReadError
from werkzeug.utils import secure_filename

from database import get_db, init_db
from etl_excel import exportar_cuadro_analisis, importar_maestro, importar_promociones
from factura_pdf import parsear_factura_consorcio

app = Flask(__name__)
app.secret_key = "rcp_logistica_multimax_unellez"
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
socketio = SocketIO(app)

init_db()


@socketio.on("join_recepcion")
def handle_join(data):
    recepcion_id = data.get("recepcion_id")
    if recepcion_id is not None:
        join_room(f"recepcion_{recepcion_id}")


@app.route("/")
def index():
    conn = get_db()
    total_productos = conn.execute("SELECT COUNT(*) FROM productos").fetchone()[0]
    total_promos = conn.execute("SELECT COUNT(*) FROM promociones").fetchone()[0]
    recepciones = conn.execute("SELECT * FROM recepciones ORDER BY id DESC").fetchall()
    conn.close()
    return render_template(
        "index.html",
        total_productos=total_productos,
        total_promos=total_promos,
        recepciones=recepciones
    )


@app.route("/cargar_excel", methods=["POST"])
def cargar_excel():
    tipo = request.form.get("tipo")
    archivo = request.files.get("archivo")
    if not archivo or archivo.filename == "":
        flash("Selecciona un archivo Excel válido.", "danger")
        return redirect(url_for("index"))

    stream = io.BytesIO(archivo.read())
    try:
        if tipo == "maestro":
            cant = importar_maestro(stream)
            flash(f"Maestro actualizado correctamente: {cant} productos procesados.", "success")
        elif tipo == "promociones":
            cant = importar_promociones(stream)
            flash(f"Promociones actualizadas: {cant} registros.", "success")
        else:
            flash("Tipo de carga no válido.", "warning")
    except Exception as e:
        flash(f"Error al procesar el archivo: {str(e)}", "danger")

    return redirect(url_for("index"))


@app.route("/recepcion/<int:recepcion_id>/editar", methods=["POST"])
def editar_recepcion(recepcion_id):
    numero_factura = request.form.get("numero_factura", "").strip()
    proveedor = request.form.get("proveedor", "").strip()
    if not numero_factura or not proveedor:
        flash("El número de factura y el proveedor son obligatorios.", "warning")
        return redirect(url_for("index"))

    conn = get_db()
    try:
        recepcion = conn.execute(
            "SELECT id FROM recepciones WHERE id = ?", (recepcion_id,)
        ).fetchone()
        if not recepcion:
            flash("La factura que intentas editar ya no existe.", "danger")
            return redirect(url_for("index"))

        try:
            conn.execute("""
                UPDATE recepciones
                SET numero_factura = ?, proveedor = ?
                WHERE id = ?
            """, (numero_factura, proveedor, recepcion_id))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            flash(
                f"Ya existe una factura con el número {numero_factura}. No se modificó.",
                "danger"
            )
            return redirect(url_for("index"))
    finally:
        conn.close()

    flash("Número de factura y proveedor actualizados correctamente.", "success")
    return redirect(url_for("index"))


@app.route("/recepcion/<int:recepcion_id>/eliminar", methods=["POST"])
def eliminar_recepcion(recepcion_id):
    conn = get_db()
    try:
        with conn:
            recepcion = conn.execute(
                "SELECT numero_factura FROM recepciones WHERE id = ?", (recepcion_id,)
            ).fetchone()
            if not recepcion:
                flash("La factura que intentas eliminar ya no existe.", "warning")
                return redirect(url_for("index"))

            conn.execute(
                "DELETE FROM detalle_recepcion WHERE recepcion_id = ?", (recepcion_id,)
            )
            conn.execute("DELETE FROM recepciones WHERE id = ?", (recepcion_id,))
    finally:
        conn.close()

    flash(
        f"Factura {recepcion['numero_factura']} y sus productos/escaneos eliminados.",
        "success"
    )
    return redirect(url_for("index"))


@app.route("/nueva_recepcion", methods=["POST"])
def nueva_recepcion():
    factura = request.form.get("numero_factura", "").strip()
    tipo_proveedor = request.form.get("tipo_proveedor", "").strip()
    nombre_proveedor = request.form.get("proveedor_nombre", "").strip()
    proveedor = "CONSORCIO LUX, C.A." if tipo_proveedor == "CONSORCIO" else nombre_proveedor
    archivo_pdf = request.files.get("factura_pdf")
    tiene_pdf = archivo_pdf is not None and archivo_pdf.filename != ""

    if tipo_proveedor not in {"CONSORCIO", "FRIHOGAR"}:
        flash("Selecciona CONSORCIO LUX o Frihogar.", "warning")
        return redirect(url_for("index"))
    if tipo_proveedor == "FRIHOGAR" and not nombre_proveedor:
        flash("Escribe el nombre de la empresa proveedora de Frihogar.", "warning")
        return redirect(url_for("index"))
    if tipo_proveedor == "FRIHOGAR" and tiene_pdf:
        flash("Frihogar se registra manualmente; no adjuntes una factura PDF.", "warning")
        return redirect(url_for("index"))
    if tiene_pdf and not archivo_pdf.filename.lower().endswith(".pdf"):
        flash("Adjunta una factura en formato PDF.", "danger")
        return redirect(url_for("index"))
    if not factura and not tiene_pdf:
        flash("Escribe el número de factura o adjunta el PDF de Consorcio Lux.", "warning")
        return redirect(url_for("index"))

    lineas_factura = []
    if tiene_pdf:
        try:
            factura_pdf, lineas_factura = parsear_factura_consorcio(
                io.BytesIO(archivo_pdf.read())
            )
        except (ValueError, PdfReadError) as exc:
            flash(f"No se pudo cargar la factura: {exc}", "danger")
            return redirect(url_for("index"))

        if factura and factura != factura_pdf:
            flash(
                f"El número escrito ({factura}) no coincide con el número del PDF "
                f"({factura_pdf}). Revisa la factura.",
                "danger"
            )
            return redirect(url_for("index"))
        factura = factura_pdf

    conn = get_db()
    existente = conn.execute(
        "SELECT id, proveedor, tipo_proveedor FROM recepciones WHERE numero_factura = ?",
        (factura,)
    ).fetchone()
    if existente:
        rec_id = existente["id"]
        mismo_tipo = existente["tipo_proveedor"] == tipo_proveedor
        mismo_proveedor = (
            existente["proveedor"] or ""
        ).strip().casefold() == proveedor.casefold()
        proveedor_legado_coincide = (
            existente["tipo_proveedor"] is None
            and (
                (tipo_proveedor == "CONSORCIO" and "consorcio lux" in proveedor.casefold())
                or (tipo_proveedor == "FRIHOGAR" and existente["proveedor"] == "FRIHOGAR")
            )
        )
        if not (mismo_tipo and mismo_proveedor) and not proveedor_legado_coincide:
            conn.close()
            flash(
                f"La factura {factura} ya existe con el proveedor "
                f"{existente['proveedor'] or 'no especificado'}. No se modificó.",
                "danger"
            )
            return redirect(url_for("index"))

        if tiene_pdf:
            cantidades_existentes = {
                row["sku"]: row["cantidad_facturada"]
                for row in conn.execute("""
                    SELECT sku, cantidad_facturada
                    FROM detalle_recepcion
                    WHERE recepcion_id = ? AND cantidad_facturada IS NOT NULL
                """, (rec_id,))
            }
            cantidades_nuevas = {
                linea["sku"]: linea["cantidad"] for linea in lineas_factura
            }
            if cantidades_existentes:
                if cantidades_existentes != cantidades_nuevas:
                    conn.close()
                    flash(
                        f"La factura {factura} ya tiene un PDF con productos o cantidades "
                        "diferentes. No se modificó.",
                        "danger"
                    )
                    return redirect(url_for("index"))
                mensaje = f"La factura {factura} ya tenía sus productos cargados."
            else:
                detalles_previos = conn.execute("""
                    SELECT COUNT(*) FROM detalle_recepcion WHERE recepcion_id = ?
                """, (rec_id,)).fetchone()[0]
                if detalles_previos:
                    conn.close()
                    flash(
                        f"La factura {factura} ya tiene productos registrados manualmente. "
                        "No se reemplazaron para proteger esos datos.",
                        "danger"
                    )
                    return redirect(url_for("index"))
                conn.executemany("""
                    INSERT INTO detalle_recepcion
                        (recepcion_id, sku, cantidad_recibida, cantidad_facturada)
                    VALUES (?, ?, 0, ?)
                """, [
                    (rec_id, linea["sku"], linea["cantidad"])
                    for linea in lineas_factura
                ])
                conn.commit()
                mensaje = (
                    f"Factura {factura} actualizada desde el PDF: "
                    f"{len(lineas_factura)} productos y "
                    f"{sum(linea['cantidad'] for linea in lineas_factura)} unidades."
                )
        else:
            mensaje = f"La factura {factura} ya está registrada."
        conn.close()
        flash(f"{mensaje} Se abrió el registro existente.", "info")
        return redirect(url_for("pistoleo", recepcion_id=rec_id))

    cur = conn.execute(
        "INSERT INTO recepciones (numero_factura, proveedor, tipo_proveedor) VALUES (?, ?, ?)",
        (factura, proveedor, tipo_proveedor)
    )
    rec_id = cur.lastrowid
    if lineas_factura:
        conn.executemany("""
            INSERT INTO detalle_recepcion
                (recepcion_id, sku, cantidad_recibida, cantidad_facturada)
            VALUES (?, ?, 0, ?)
        """, [
            (rec_id, linea["sku"], linea["cantidad"])
            for linea in lineas_factura
        ])
    conn.commit()
    conn.close()
    if lineas_factura:
        flash(
            f"Factura {factura} cargada: {len(lineas_factura)} productos y "
            f"{sum(linea['cantidad'] for linea in lineas_factura)} unidades. "
            "Escanea cada producto para validar la recepción.",
            "success"
        )
    return redirect(url_for("pistoleo", recepcion_id=rec_id))


@app.route("/recepcion/<int:recepcion_id>")
def pistoleo(recepcion_id):
    conn = get_db()
    rec = conn.execute("SELECT * FROM recepciones WHERE id = ?", (recepcion_id,)).fetchone()
    if not rec:
        conn.close()
        flash("La recepción no existe.", "danger")
        return redirect(url_for("index"))

    items = conn.execute("""
        SELECT
            d.id, d.sku, d.codigo_escaneado, d.cantidad_recibida, d.cantidad_facturada,
            COALESCE(p.marca, 'N/D') AS marca,
            COALESCE(p.descripcion, 'SIN DESCRIPCIÓN EN MAESTRO') AS descripcion,
            COALESCE(p.inv_disponible, 0) AS inv,
            COALESCE(p.precio_venta, 0) AS p_venta,
            pr.precio_promo AS p_promo
        FROM detalle_recepcion d
        LEFT JOIN productos p ON d.sku = p.sku
        LEFT JOIN promociones pr ON d.sku = pr.sku
        WHERE d.recepcion_id = ?
        ORDER BY d.id DESC
    """, (recepcion_id,)).fetchall()
    conn.close()
    return render_template("pistoleo.html", rec=rec, items=items)


@app.route("/api/escanear/<int:recepcion_id>", methods=["POST"])
def api_escanear(recepcion_id):
    data = request.get_json() or {}
    codigo = str(data.get("codigo", "")).strip()
    try:
        cantidad = max(1, int(data.get("cantidad", 1)))
    except (ValueError, TypeError):
        cantidad = 1

    if not codigo:
        return jsonify({"status": "error", "msg": "Código vacío."}), 400

    conn = get_db()
    recepcion = conn.execute(
        "SELECT id FROM recepciones WHERE id = ?", (recepcion_id,)
    ).fetchone()
    if not recepcion:
        conn.close()
        return jsonify({"status": "error", "msg": "La recepción ya no existe."}), 404

    prod = conn.execute("""
        SELECT * FROM productos
        WHERE UPPER(codigo_barras) = UPPER(?)
           OR UPPER(codigo_qr) = UPPER(?)
           OR UPPER(sku) = UPPER(?)
        LIMIT 1
    """, (codigo, codigo, codigo)).fetchone()

    if not prod:
        conn.close()
        return jsonify({
            "status": "not_found",
            "msg": (
                f"El código '{codigo}' no aparece en el Maestro. Si el producto tiene "
                "QR o SKU, escanéalo; si no tiene una barra reconocida, ingresa el SKU "
                "del Maestro para asociar el código."
            )
        })

    sku = prod["sku"]
    detalle = conn.execute("""
        SELECT id, cantidad_recibida, cantidad_facturada
        FROM detalle_recepcion
        WHERE recepcion_id = ? AND sku = ?
    """, (recepcion_id, sku)).fetchone()
    tiene_factura_cargada = conn.execute("""
        SELECT 1 FROM detalle_recepcion
        WHERE recepcion_id = ? AND cantidad_facturada IS NOT NULL
        LIMIT 1
    """, (recepcion_id,)).fetchone() is not None

    if tiene_factura_cargada and not detalle:
        conn.close()
        return jsonify({
            "status": "not_in_invoice",
            "msg": f"El SKU {sku} no está en la factura cargada. No se registró el escaneo."
        })

    recibida = (detalle["cantidad_recibida"] if detalle else 0) + cantidad
    esperada = detalle["cantidad_facturada"] if detalle else None
    if esperada is not None and recibida > esperada:
        conn.close()
        return jsonify({
            "status": "over_quantity",
            "msg": (
                f"{sku}: la factura indica {esperada} unidades y ya hay "
                f"{detalle['cantidad_recibida']} registradas. No se agregó el escaneo."
            )
        })

    conn.execute("""
        INSERT INTO detalle_recepcion (recepcion_id, codigo_escaneado, sku, cantidad_recibida)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(recepcion_id, sku) DO UPDATE SET
            cantidad_recibida = cantidad_recibida + excluded.cantidad_recibida,
            codigo_escaneado = excluded.codigo_escaneado
    """, (recepcion_id, codigo, sku, cantidad))
    conn.commit()
    conn.close()

    socketio.emit("actualizacion_tabla", {"recepcion_id": recepcion_id}, room=f"recepcion_{recepcion_id}")
    if esperada is not None:
        msg = (
            f"Validado: {sku}, {recibida} de {esperada} unidades."
            if recibida == esperada
            else f"Producto correcto: {sku}, {recibida} de {esperada} unidades."
        )
    else:
        msg = f"Registrado: {sku}, cantidad {recibida}."
    return jsonify({
        "status": "ok",
        "sku": sku,
        "descripcion": prod["descripcion"],
        "msg": msg,
        "recibida": recibida,
        "esperada": esperada
    })


@app.route("/api/asociar_barra/<int:recepcion_id>", methods=["POST"])
def api_asociar_barra(recepcion_id):
    data = request.get_json() or {}
    barra = str(data.get("barra", "")).strip()
    sku = str(data.get("sku", "")).strip().upper()
    try:
        cantidad = max(1, int(data.get("cantidad", 1)))
    except (ValueError, TypeError):
        cantidad = 1

    if not barra or not sku:
        return jsonify({"status": "error", "msg": "Debes indicar tanto la barra como el SKU."}), 400

    conn = get_db()
    recepcion = conn.execute(
        "SELECT id FROM recepciones WHERE id = ?", (recepcion_id,)
    ).fetchone()
    if not recepcion:
        conn.close()
        return jsonify({"status": "error", "msg": "La recepción ya no existe."}), 404

    prod = conn.execute("SELECT * FROM productos WHERE UPPER(sku) = ?", (sku,)).fetchone()
    if not prod:
        conn.close()
        return jsonify({"status": "error", "msg": f"El SKU '{sku}' tampoco existe en el Maestro."})

    detalle = conn.execute("""
        SELECT cantidad_recibida, cantidad_facturada
        FROM detalle_recepcion
        WHERE recepcion_id = ? AND sku = ?
    """, (recepcion_id, prod["sku"])).fetchone()
    tiene_factura_cargada = conn.execute("""
        SELECT 1 FROM detalle_recepcion
        WHERE recepcion_id = ? AND cantidad_facturada IS NOT NULL
        LIMIT 1
    """, (recepcion_id,)).fetchone() is not None
    if tiene_factura_cargada and not detalle:
        conn.close()
        return jsonify({
            "status": "not_in_invoice",
            "msg": f"El SKU {prod['sku']} no está en la factura cargada; no se asoció el código."
        })

    recibida = (detalle["cantidad_recibida"] if detalle else 0) + cantidad
    esperada = detalle["cantidad_facturada"] if detalle else None
    if esperada is not None and recibida > esperada:
        conn.close()
        return jsonify({
            "status": "over_quantity",
            "msg": (
                f"{prod['sku']}: la factura indica {esperada} unidades y ya hay "
                f"{detalle['cantidad_recibida']} registradas. No se agregó el escaneo."
            )
        })

    conn.execute("UPDATE productos SET codigo_barras = ? WHERE sku = ?", (barra, prod["sku"]))
    conn.execute("""
        INSERT INTO detalle_recepcion (recepcion_id, codigo_escaneado, sku, cantidad_recibida)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(recepcion_id, sku) DO UPDATE SET
            cantidad_recibida = cantidad_recibida + excluded.cantidad_recibida,
            codigo_escaneado = excluded.codigo_escaneado
    """, (recepcion_id, barra, prod["sku"], cantidad))
    conn.commit()
    conn.close()

    socketio.emit("actualizacion_tabla", {"recepcion_id": recepcion_id}, room=f"recepcion_{recepcion_id}")
    return jsonify({
        "status": "ok",
        "msg": f"Código asociado y registrado para {prod['sku']}: {recibida} unidades.",
        "recibida": recibida,
        "esperada": esperada
    })


@app.route("/api/actualizar_cantidad/<int:detalle_id>", methods=["POST"])
def api_actualizar_cantidad(detalle_id):
    data = request.get_json() or {}
    try:
        nueva_cant = int(data.get("cantidad", 0))
    except (ValueError, TypeError):
        return jsonify({"status": "error", "msg": "Cantidad inválida."}), 400

    conn = get_db()
    rec = conn.execute("SELECT recepcion_id FROM detalle_recepcion WHERE id = ?", (detalle_id,)).fetchone()
    if nueva_cant <= 0:
        conn.execute("DELETE FROM detalle_recepcion WHERE id = ?", (detalle_id,))
    else:
        conn.execute("UPDATE detalle_recepcion SET cantidad_recibida = ? WHERE id = ?", (nueva_cant, detalle_id))
    conn.commit()
    conn.close()

    if rec:
        socketio.emit("actualizacion_tabla", {"recepcion_id": rec["recepcion_id"]}, room=f"recepcion_{rec['recepcion_id']}")
    return jsonify({"status": "ok"})


@app.route("/exportar/<int:recepcion_id>")
def exportar(recepcion_id):
    buffer, numero_factura = exportar_cuadro_analisis(recepcion_id)
    if buffer is None:
        flash("La recepción solicitada no existe.", "danger")
        return redirect(url_for("index"))

    factura_segura = secure_filename(str(numero_factura)) or str(recepcion_id)
    filename = f"ANALISIS_FACTURA_{factura_segura}.xlsx"

    return send_file(
        buffer,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


if __name__ == "__main__":
    host = os.environ.get("RCP_HOST", "127.0.0.1")
    url_host = "10.10.46.80" if host == "0.0.0.0" else host
    print(f"RCP LOGISTICA activo: http://{url_host}:5000")
    socketio.run(app, host=host, port=5000, debug=False, allow_unsafe_werkzeug=True)
