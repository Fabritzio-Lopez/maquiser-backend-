"""
Generador puro de Facturas PDF (PDF 1.4) para Maquiser SRL Cloud ERP.
Sin dependencias externas: usa primitivas vectoriales PDF, WinAnsiEncoding
para acentos en español y compresión zlib estándar.
"""
from datetime import datetime
import textwrap
import zlib
from typing import List, Dict, Any, Optional


def _pdf_escape(text: str) -> bytes:
    """Codifica texto a cp1252 (WinAnsi) y escapa caracteres especiales de PDF."""
    cleaned = (text or "").replace("\r", " ").replace("\n", " ")
    raw = cleaned.encode("cp1252", errors="replace")
    out = bytearray()
    for b in raw:
        if b in (40, 41, 92):  # '(', ')', '\'
            out.append(92)
        out.append(b)
    return bytes(out)


def _monto_en_letras(amount: float) -> str:
    """Convierte un monto numérico a literal básico en Bolivianos (ej. 180.50 -> CIENTO OCHENTA 50/100 BOLIVIANOS)."""
    entero = int(abs(amount))
    centavos = int(round((abs(amount) - entero) * 100))
    if centavos == 100:
        entero += 1
        centavos = 0

    unidades = ["", "UNO", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
    especiales = {
        10: "DIEZ", 11: "ONCE", 12: "DOCE", 13: "TRECE", 14: "CATORCE", 15: "QUINCE",
        16: "DIECISEIS", 17: "DIECISIETE", 18: "DIECIOCHO", 19: "DIECINUEVE",
        20: "VEINTE", 21: "VEINTIUNO", 22: "VEINTIDOS", 23: "VEINTITRES", 24: "VEINTICUATRO",
        25: "VEINTICINCO", 26: "VEINTISEIS", 27: "VEINTISIETE", 28: "VEINTIOCHO", 29: "VEINTINUEVE",
    }
    decenas = ["", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
    centenas = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]

    def _centena(n: int) -> str:
        if n == 0:
            return ""
        if n == 100:
            return "CIEN"
        c, r = divmod(n, 100)
        parts = [centenas[c]] if c else []
        if r in especiales:
            parts.append(especiales[r])
        elif r > 0:
            d, u = divmod(r, 10)
            if d > 0 and u > 0:
                parts.append(f"{decenas[d]} Y {unidades[u]}")
            elif d > 0:
                parts.append(decenas[d])
            else:
                parts.append(unidades[u])
        return " ".join(parts)

    def _convert(n: int) -> str:
        if n == 0:
            return "CERO"
        if n >= 1_000_000:
            m, r = divmod(n, 1_000_000)
            m_txt = "UN MILLON" if m == 1 else f"{_convert(m)} MILLONES"
            return f"{m_txt} {_convert(r)}".strip() if r else m_txt
        if n >= 1000:
            k, r = divmod(n, 1000)
            k_txt = "MIL" if k == 1 else f"{_centena(k)} MIL"
            return f"{k_txt} {_centena(r)}".strip() if r else k_txt
        return _centena(n)

    return f"{_convert(entero)} {centavos:02d}/100 BOLIVIANOS"


def _fmt_bs(val: float) -> str:
    return f"Bs. {val:,.2f}"


def generate_invoice_pdf(invoice_data: Dict[str, Any]) -> bytes:
    """
    Genera el binario PDF completo de la factura de Maquiser SRL.
    invoice_data keys esperadas:
      invoice_number, order_code, partner_name, nit_ci, contact_name,
      email, phone, state, issued_at, items (list), notes, total
    """
    W, H = 595.28, 841.89  # A4
    ops: List[bytes] = []

    def rect(x: float, y: float, w: float, h: float, fill_rgb=None, stroke_rgb=None, line_w: float = 0.75):
        if fill_rgb:
            ops.append(f"{fill_rgb[0]:.3f} {fill_rgb[1]:.3f} {fill_rgb[2]:.3f} rg\n".encode("ascii"))
        if stroke_rgb:
            ops.append(f"{line_w:.2f} w {stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG\n".encode("ascii"))
        op = "B" if (fill_rgb and stroke_rgb) else ("f" if fill_rgb else "S")
        ops.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re {op}\n".encode("ascii"))

    def text(x: float, y: float, txt: str, font: str = "F1", size: float = 10, rgb=(0.06, 0.09, 0.16)):
        esc = _pdf_escape(txt)
        ops.append(
            f"BT /{font} {size:.1f} Tf {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg "
            f"1 0 0 1 {x:.2f} {y:.2f} Tm (".encode("ascii") + esc + b") Tj ET\n"
        )

    def text_right(x_right: float, y: float, txt: str, font: str = "F1", size: float = 10, rgb=(0.06, 0.09, 0.16)):
        # Ancho aproximado promedio en Helvetica para alineación limpia a la derecha
        factor = 0.54 if font == "F2" else 0.50
        approx_w = sum(0.28 if c in " .,:;iIl1" else (0.72 if c in "MWmw" else factor) for c in txt) * size
        text(x_right - approx_w, y, txt, font=font, size=size, rgb=rgb)

    def line(x1: float, y1: float, x2: float, y2: float, stroke_rgb=(0.82, 0.85, 0.90), line_w: float = 0.75):
        ops.append(f"{line_w:.2f} w {stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S\n".encode("ascii"))

    # Datos normalizados
    invoice_num = str(invoice_data.get("invoice_number") or "FAC-2026-0001")
    order_code = str(invoice_data.get("order_code") or "PED-2026-001")
    partner_name = str(invoice_data.get("partner_name") or "Cliente Particular")
    nit_ci = str(invoice_data.get("nit_ci") or "S/N")
    contact_name = str(invoice_data.get("contact_name") or partner_name)
    email = str(invoice_data.get("email") or "No especificado")
    phone = str(invoice_data.get("phone") or "No especificado")
    state_label = str(invoice_data.get("state") or "CONFIRMADO").upper().replace("_", " ")
    notes = str(invoice_data.get("notes") or "").strip()
    total = float(invoice_data.get("total") or 0.0)

    issued_raw = invoice_data.get("issued_at")
    if isinstance(issued_raw, datetime):
        issued_str = issued_raw.strftime("%d/%m/%Y %H:%M")
    elif issued_raw:
        issued_str = str(issued_raw)[:16].replace("T", " ")
    else:
        issued_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    # 1. Encabezado corporativo azul marino
    rect(0, H - 118, W, 118, fill_rgb=(0.06, 0.09, 0.16))
    rect(0, H - 122, W, 4, fill_rgb=(0.15, 0.39, 0.92))

    text(40, H - 46, "MAQUISER SRL", font="F2", size=22, rgb=(1, 1, 1))
    text(40, H - 64, "CONFECCION TEXTIL, UNIFORMES Y ROPA INDUSTRIAL", font="F2", size=8.5, rgb=(0.58, 0.77, 0.99))
    text(40, H - 82, "Av. Blanco Galindo Km 4.5 - Cochabamba, Bolivia", font="F1", size=8.5, rgb=(0.80, 0.85, 0.92))
    text(40, H - 96, "NIT Emisor: 348921024  |  Tel: +591 4 4520190  |  ventas@maquiser.bo", font="F1", size=8.5, rgb=(0.80, 0.85, 0.92))

    # Caja derecha: FACTURA
    rect(W - 215, H - 104, 175, 82, fill_rgb=(0.11, 0.17, 0.29), stroke_rgb=(0.24, 0.51, 0.96), line_w=1.0)
    text(W - 203, H - 40, "FACTURA COMERCIAL", font="F2", size=11.5, rgb=(1, 1, 1))
    text(W - 203, H - 56, f"Nro: {invoice_num}", font="F2", size=10, rgb=(0.38, 0.76, 0.98))
    text(W - 203, H - 71, f"Ref. Cotizacion: {order_code}", font="F1", size=8.2, rgb=(0.85, 0.90, 0.96))
    text(W - 203, H - 84, f"Fecha: {issued_str}", font="F1", size=8.2, rgb=(0.85, 0.90, 0.96))
    text(W - 203, H - 97, f"Estado: {state_label}", font="F2", size=8.0, rgb=(0.43, 0.91, 0.72))

    # 2. Tarjeta de datos del cliente
    card_top = H - 140
    card_h = 84
    rect(40, card_top - card_h, W - 80, card_h, fill_rgb=(0.97, 0.98, 0.99), stroke_rgb=(0.85, 0.88, 0.93), line_w=0.8)
    text(52, card_top - 18, "DATOS DEL CLIENTE / INSTITUCION", font="F2", size=8.5, rgb=(0.15, 0.39, 0.92))
    line(52, card_top - 24, W - 52, card_top - 24, stroke_rgb=(0.88, 0.91, 0.95), line_w=0.6)

    text(52, card_top - 40, "Razon Social:", font="F2", size=8.5, rgb=(0.35, 0.40, 0.48))
    text(122, card_top - 40, partner_name[:42], font="F2", size=9.2, rgb=(0.06, 0.09, 0.16))
    text(370, card_top - 40, "NIT / CI:", font="F2", size=8.5, rgb=(0.35, 0.40, 0.48))
    text(418, card_top - 40, nit_ci[:24], font="F2", size=9.2, rgb=(0.06, 0.09, 0.16))

    text(52, card_top - 56, "Contacto:", font="F2", size=8.5, rgb=(0.35, 0.40, 0.48))
    text(122, card_top - 56, contact_name[:38], font="F1", size=8.8, rgb=(0.15, 0.20, 0.28))
    text(370, card_top - 56, "Telefono:", font="F2", size=8.5, rgb=(0.35, 0.40, 0.48))
    text(418, card_top - 56, phone[:24], font="F1", size=8.8, rgb=(0.15, 0.20, 0.28))

    text(52, card_top - 72, "Correo:", font="F2", size=8.5, rgb=(0.35, 0.40, 0.48))
    text(122, card_top - 72, email[:42], font="F1", size=8.8, rgb=(0.15, 0.20, 0.28))
    text(370, card_top - 72, "Moneda:", font="F2", size=8.5, rgb=(0.35, 0.40, 0.48))
    text(418, card_top - 72, "Bolivianos (BOB)", font="F1", size=8.8, rgb=(0.15, 0.20, 0.28))

    # 3. Cabecera de tabla de prendas
    y_cursor = card_top - card_h - 20
    rect(40, y_cursor - 24, W - 80, 24, fill_rgb=(0.12, 0.23, 0.54))
    text(50, y_cursor - 15, "CANT.", font="F2", size=8.5, rgb=(1, 1, 1))
    text(95, y_cursor - 15, "DESCRIPCION DE PRENDA / ESPECIFICACION TEXTIL", font="F2", size=8.5, rgb=(1, 1, 1))
    text_right(455, y_cursor - 15, "P. UNIT.", font="F2", size=8.5, rgb=(1, 1, 1))
    text_right(545, y_cursor - 15, "SUBTOTAL", font="F2", size=8.5, rgb=(1, 1, 1))

    y_cursor -= 24

    items: List[Dict[str, Any]] = invoice_data.get("items") or []
    if not items:
        fallback_desc = notes if notes else f"Confeccion textil institucional - {order_code}"
        items = [{
            "name": fallback_desc,
            "quantity": 1,
            "unit_price": total,
            "subtotal": total,
        }]

    # Renderizar filas (tope seguro para dejar espacio al resumen)
    min_y_for_summary = 235
    for idx, it in enumerate(items):
        qty = int(it.get("quantity") or 1)
        unit_p = float(it.get("unit_price") if it.get("unit_price") is not None else it.get("price") or 0.0)
        sub = float(it.get("subtotal") if it.get("subtotal") is not None else (qty * unit_p))
        name = str(it.get("name") or "Prenda Textil Maquiser")
        specs_parts = []
        if it.get("color"):
            specs_parts.append(f"Color: {it['color']}")
        if it.get("fabric"):
            specs_parts.append(f"Tela: {it['fabric']}")
        if it.get("weight"):
            specs_parts.append(f"({it['weight']})")
        specs_str = " | ".join(specs_parts)

        desc_lines = textwrap.wrap(name, width=52) or [name]
        if specs_str:
            desc_lines.extend(textwrap.wrap(specs_str, width=56))

        row_h = max(24, 10 + len(desc_lines) * 12)
        if y_cursor - row_h < min_y_for_summary:
            break

        bg = (1, 1, 1) if idx % 2 == 0 else (0.97, 0.98, 0.99)
        rect(40, y_cursor - row_h, W - 80, row_h, fill_rgb=bg, stroke_rgb=(0.89, 0.91, 0.95), line_w=0.5)

        text(54, y_cursor - 15, str(qty), font="F2", size=9.0, rgb=(0.06, 0.09, 0.16))
        line_y = y_cursor - 14
        for li, ln in enumerate(desc_lines):
            is_spec = specs_str and li >= len(textwrap.wrap(name, width=52) or [name])
            text(
                95,
                line_y,
                ln,
                font="F1" if is_spec else "F2",
                size=7.8 if is_spec else 8.8,
                rgb=(0.39, 0.45, 0.54) if is_spec else (0.06, 0.09, 0.16),
            )
            line_y -= 12

        text_right(455, y_cursor - 15, _fmt_bs(unit_p), font="F1", size=8.8, rgb=(0.20, 0.25, 0.33))
        text_right(545, y_cursor - 15, _fmt_bs(sub), font="F2", size=9.0, rgb=(0.06, 0.09, 0.16))
        y_cursor -= row_h

    # 4. Observaciones y Resumen Fiscal
    y_cursor -= 16
    box_top = min(y_cursor, 240)

    # Caja izquierda: Observaciones + Son (literal)
    obs_text = notes if notes else "Cotizacion completada y confirmada en sistema ERP."
    obs_lines = textwrap.wrap(obs_text, width=44)[:4]
    rect(40, box_top - 86, 290, 86, fill_rgb=(0.98, 0.98, 0.99), stroke_rgb=(0.86, 0.89, 0.94), line_w=0.6)
    text(50, box_top - 16, "OBSERVACIONES Y DETALLE:", font="F2", size=8.0, rgb=(0.30, 0.36, 0.45))
    oy = box_top - 30
    for ol in obs_lines:
        text(50, oy, ol, font="F1", size=8.0, rgb=(0.20, 0.25, 0.33))
        oy -= 11

    literal_lines = textwrap.wrap(f"Son: {_monto_en_letras(total)}", width=45)[:2]
    ly = box_top - 68
    for ll in literal_lines:
        text(50, ly, ll, font="F2", size=7.6, rgb=(0.12, 0.23, 0.54))
        ly -= 10

    # Caja derecha: Totales
    iva_credit = round(total * 0.13, 2)
    rect(345, box_top - 86, W - 385, 86, fill_rgb=(0.97, 0.98, 1.0), stroke_rgb=(0.82, 0.86, 0.93), line_w=0.7)
    text(355, box_top - 18, "Subtotal Neto:", font="F1", size=8.5, rgb=(0.35, 0.40, 0.48))
    text_right(545, box_top - 18, _fmt_bs(total), font="F2", size=8.8, rgb=(0.06, 0.09, 0.16))

    text(355, box_top - 34, "IVA 13% (Credito Fiscal):", font="F1", size=8.0, rgb=(0.35, 0.40, 0.48))
    text_right(545, box_top - 34, _fmt_bs(iva_credit), font="F1", size=8.3, rgb=(0.25, 0.30, 0.38))

    text(355, box_top - 49, "Descuento Aplicado:", font="F1", size=8.0, rgb=(0.35, 0.40, 0.48))
    text_right(545, box_top - 49, "Bs. 0.00", font="F1", size=8.3, rgb=(0.25, 0.30, 0.38))

    rect(345, box_top - 86, W - 385, 28, fill_rgb=(0.15, 0.39, 0.92))
    text(355, box_top - 76, "TOTAL A PAGAR:", font="F2", size=9.5, rgb=(1, 1, 1))
    text_right(545, box_top - 76, _fmt_bs(total), font="F2", size=11.0, rgb=(1, 1, 1))

    # 5. Pie de pagina
    line(40, 62, W - 40, 62, stroke_rgb=(0.85, 0.88, 0.92), line_w=0.7)
    text(40, 47, "Maquiser SRL - Cloud ERP Textil & Confeccion Industrial (Supabase PostgreSQL)", font="F2", size=8.0, rgb=(0.35, 0.40, 0.48))
    text(40, 35, "Documento de factura generado automaticamente al completar la cotizacion comercial.", font="F1", size=7.8, rgb=(0.50, 0.56, 0.65))
    text_right(W - 40, 35, f"Doc: {invoice_num}", font="F1", size=7.8, rgb=(0.50, 0.56, 0.65))

    # Construir objetos PDF 1.4
    stream_bytes = zlib.compress(b"".join(ops))

    objects: List[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            f"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W:.2f} {H:.2f}] "
            f"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n"
        ).encode("ascii"),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>\nendobj\n",
        (
            f"6 0 obj\n<< /Length {len(stream_bytes)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)
