import os
import json
import urllib.request
import urllib.error
import logging
from typing import Optional, Tuple
from dotenv import load_dotenv
from sqlalchemy import text

load_dotenv()

logger = logging.getLogger("slack_service")

# Caché en memoria + respaldo en variable de entorno
_CACHED_WEBHOOK_URL: str = os.getenv("SLACK_WEBHOOK_URL", "").strip()


def _ensure_config_table_and_read() -> str:
    """Lee la URL del webhook persistida en Supabase (tabla erp_config) para sobrevivir reinicios de Render."""
    try:
        from database import engine
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS erp_config (
                    key VARCHAR(100) PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                )
            """))
            row = conn.execute(
                text("SELECT value FROM erp_config WHERE key = 'SLACK_WEBHOOK_URL'")
            ).fetchone()
            if row and row[0]:
                return str(row[0]).strip()
    except Exception as e:
        logger.warning(f"No se pudo leer erp_config en Supabase: {e}")
    return ""


def _save_webhook_to_db(url: str):
    """Guarda o actualiza el webhook de Slack en Supabase PostgreSQL."""
    try:
        from database import engine
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS erp_config (
                    key VARCHAR(100) PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                )
            """))
            conn.execute(
                text("""
                    INSERT INTO erp_config (key, value, updated_at)
                    VALUES ('SLACK_WEBHOOK_URL', :val, NOW())
                    ON CONFLICT (key) DO UPDATE
                    SET value = EXCLUDED.value, updated_at = NOW()
                """),
                {"val": url}
            )
    except Exception as e:
        logger.warning(f"No se pudo guardar webhook en Supabase: {e}")


def set_slack_webhook(url: str):
    """Actualiza la URL del webhook en memoria, Supabase y .env local."""
    global _CACHED_WEBHOOK_URL
    clean = url.strip()
    _CACHED_WEBHOOK_URL = clean
    os.environ["SLACK_WEBHOOK_URL"] = clean
    _save_webhook_to_db(clean)
    try:
        env_path = os.path.join(os.path.dirname(__file__), ".env")
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                content = f.read()
            if "SLACK_WEBHOOK_URL=" in content:
                import re
                content = re.sub(r'SLACK_WEBHOOK_URL=.*', f'SLACK_WEBHOOK_URL={clean}', content)
            else:
                content += f"\nSLACK_WEBHOOK_URL={clean}\n"
            with open(env_path, "w", encoding="utf-8") as f:
                f.write(content)
    except Exception as e:
        logger.warning(f"No se pudo guardar webhook en .env local: {e}")


def get_slack_webhook() -> str:
    """Retorna la URL actual del webhook (env -> caché -> Supabase)."""
    global _CACHED_WEBHOOK_URL
    env_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if env_url.startswith("https://hooks.slack.com/"):
        _CACHED_WEBHOOK_URL = env_url
        return env_url
    if _CACHED_WEBHOOK_URL.startswith("https://hooks.slack.com/"):
        return _CACHED_WEBHOOK_URL
    db_url = _ensure_config_table_and_read()
    if db_url.startswith("https://hooks.slack.com/"):
        _CACHED_WEBHOOK_URL = db_url
        return db_url
    return _CACHED_WEBHOOK_URL or env_url


def is_slack_configured() -> bool:
    """Verifica si hay una URL válida de Incoming Webhook configurada."""
    url = get_slack_webhook()
    return bool(url and url.startswith("https://hooks.slack.com/"))


def send_slack_message_detailed(msg_text: str, blocks: Optional[list] = None) -> Tuple[bool, bool, str]:
    """
    Envía un mensaje a Slack y retorna (success, configured, detail_message).
    """
    webhook_url = get_slack_webhook()
    if not webhook_url or not webhook_url.startswith("https://hooks.slack.com/"):
        logger.info(f"[Slack Simulado] {msg_text}")
        return (
            False,
            False,
            "Falta configurar la URL del Webhook de Slack. Haz clic en 'Configurar Webhook', pega tu enlace https://hooks.slack.com/services/... y guárdalo."
        )

    payload = {"text": msg_text}
    if blocks:
        payload["blocks"] = blocks

    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            webhook_url,
            data=data,
            headers={"Content-Type": "application/json", "User-Agent": "Maquiser-ERP/2.0"}
        )
        with urllib.request.urlopen(req, timeout=8) as response:
            ok = response.status in (200, 204)
            return ok, True, "¡Mensaje enviado exitosamente a tu canal de Slack!"
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        logger.error(f"Slack HTTP Error {e.code}: {err_body}")
        return (
            False,
            True,
            f"Slack rechazó el Webhook (HTTP {e.code}: {err_body or e.reason}). Genera un nuevo Incoming Webhook en api.slack.com/apps y vuelve a guardarlo."
        )
    except Exception as e:
        logger.error(f"Error al enviar mensaje a Slack: {e}")
        return False, True, f"Error de red al conectar con Slack: {e}"


def send_slack_message(msg_text: str, blocks: Optional[list] = None) -> bool:
    """Envía un mensaje formateado a Slack (no bloquea flujos de negocio si no está configurado)."""
    webhook_url = get_slack_webhook()
    if not webhook_url or not webhook_url.startswith("https://hooks.slack.com/"):
        logger.info(f"[Slack Simulado] {msg_text}")
        return True
    ok, _, _ = send_slack_message_detailed(msg_text, blocks)
    return ok


# ==============================================================================
# NOTIFICACIONES OFICIALES DEL FLUJO TEXTIL (GUÍA METODOLÓGICA PASO 3.2)
# ==============================================================================
def notify_slack_new_product(product_name: str, price: float, stock: int):
    msg = (
        f"🧥 *Nuevo Producto Registrado en Maquiser SRL*\n"
        f"• *Producto:* {product_name}\n"
        f"• *Precio:* Bs. {price:.2f}\n"
        f"• *Stock Inicial:* {stock} unidades"
    )
    return send_slack_message(msg)


def notify_slack_new_sale(partner_name: str, amount_total: float, state: str = "Confirmado", items_summary: str = ""):
    detail = f"\n• *Detalle:* {items_summary}" if items_summary else ""
    msg = (
        f"📋 *Nuevo Pedido / Cotización en Maquiser SRL*\n"
        f"• *Cliente:* {partner_name}\n"
        f"• *Monto Total:* Bs. {amount_total:,.2f}\n"
        f"• *Estado:* {state}{detail}\n"
        f"• *Origen:* Showroom 3D & Catálogo Web"
    )
    return send_slack_message(msg)


def notify_slack_production_stage(order_name: str, product_name: str, stage_name: str, responsible: str = "Taller Central"):
    msg = (
        f"🏭 *Actualización de Taller MRP - Maquiser SRL*\n"
        f"• *Lote de Confección:* {order_name} ({product_name})\n"
        f"• *Nueva Estación:* {stage_name}\n"
        f"• *Responsable:* {responsible}\n"
        f"• *Planta:* La Paz / El Alto, Bolivia"
    )
    return send_slack_message(msg)


def notify_slack_inventory_update(insumo_name: str, quantity: float, unit: str, is_low: bool = False):
    alert_header = "⚠️ *ALERTA: STOCK CRÍTICO DE MATERIA PRIMA*" if is_low else "🧵 *Nuevo Ingreso a Almacén Textil*"
    msg = (
        f"{alert_header}\n"
        f"• *Insumo / Tela:* {insumo_name}\n"
        f"• *Stock Registrado:* {quantity} {unit}\n"
        f"• *Almacén:* Central de Telas y Avíos Maquiser SRL"
    )
    return send_slack_message(msg)


def notify_slack_client_access(client_name: str, institution_name: Optional[str], client_type: str):
    origin_label = institution_name if institution_name else "Cliente Independiente / Particular"
    msg = (
        f"👤 *Nuevo Ingreso de Cliente al Catálogo & Visor 3D*\n"
        f"• *Cliente:* {client_name}\n"
        f"• *Institución / Tipo:* {origin_label} ({client_type})"
    )
    return send_slack_message(msg)


def notify_slack_new_supplier(supplier_name: str, city: str, products: Optional[str] = None):
    prods_line = f"\n• *Suministra:* {products}" if products else ""
    msg = (
        f"🚚 *Nuevo Proveedor Textil Registrado en Maquiser SRL*\n"
        f"• *Proveedor:* {supplier_name}\n"
        f"• *Ciudad:* {city or 'Bolivia'}{prods_line}"
    )
    return send_slack_message(msg)


def notify_slack_test_ping() -> Tuple[bool, bool, str]:
    """Prueba real de conexión con Slack devolviendo detalle exacto."""
    msg = (
        f"🚀 *¡Conexión Exitosa con Maquiser SRL Cloud ERP!*\n"
        f"• *Sistema:* FastAPI + React Three.js + Supabase PostgreSQL\n"
        f"• *Motor Inteligente:* Maquiser AI-DSS activo\n"
        f"• *Estado:* Operativo y listo para recibir alertas en tiempo real."
    )
    return send_slack_message_detailed(msg)


def notify_slack_intelligent_report(health_index: float, alerts: list) -> Tuple[bool, bool, str]:
    """Envía el diagnóstico del Motor Inteligente Maquiser AI-DSS a Slack con detalle de respuesta."""
    top_lines = []
    for a in alerts[:4]:
        icon = "🚨" if a.get("severity") == "CRITICA" else "⚠️" if a.get("severity") == "PREVENTIVA" else "💡"
        top_lines.append(f"{icon} *{a.get('title')}* (Riesgo: {a.get('score')}%)\n   _{a.get('recommendation')}_")
    body = "\n".join(top_lines) if top_lines else "✅ Sin riesgos críticos detectados en la planta."
    msg = (
        f"🧠 *Diagnóstico Inteligente de Planta - Maquiser AI-DSS*\n"
        f"• *Índice de Salud Operativa:* {health_index}%\n"
        f"• *Alertas Activas:* {len(alerts)}\n\n"
        f"{body}"
    )
    return send_slack_message_detailed(msg)
