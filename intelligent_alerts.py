"""
Motor de Inferencia y Alertas Inteligentes (Sistema Basado en Reglas y Lógica Difusa)
Maquiser SRL - Cloud ERP Textil (Sistemas Informáticos y Sistemas Inteligentes)

Técnicas implementadas:
1. Base de Conocimiento Textil (BOM heurístico por tipo de prenda).
2. Encadenamiento hacia adelante (Forward Chaining) cruzando Inventario, Producción (MRP) y Ventas.
3. Evaluación Multicriterio con Lógica Difusa (Scoring de Criticidad 0-100).
4. Predicción de Días de Cobertura (Burn-rate) y Detección de Cuellos de Botella.
5. Recomendación Prescriptiva Cuantificada y Simulación What-If.
"""

from typing import List, Dict, Any, Optional
from datetime import datetime
import math


# Base de conocimiento textil: consumo estimado por prenda terminada
TEXTILE_BOM_RULES = [
    {
        "rule_id": "BOM-UNIFORME",
        "keywords": ["uniforme", "chaqueta", "pantalón", "pantalon", "falda", "sastre"],
        "requirements": [
            {"insumo_match": ["drill", "gabardina", "sarga"], "qty_per_unit": 1.65, "unit": "metros", "label": "Tela principal (Drill/Gabardina)"},
            {"insumo_match": ["botón", "boton"], "qty_per_unit": 5.0, "unit": "piezas", "label": "Botones"},
            {"insumo_match": ["cierre"], "qty_per_unit": 1.0, "unit": "piezas", "label": "Cierre metálico"},
            {"insumo_match": ["hilo"], "qty_per_unit": 0.04, "unit": "conos", "label": "Hilo poliéster"},
        ],
    },
    {
        "rule_id": "BOM-CAMISA",
        "keywords": ["camisa", "blusa", "popelina", "oxford"],
        "requirements": [
            {"insumo_match": ["popelina", "oxford", "blanca"], "qty_per_unit": 1.45, "unit": "metros", "label": "Tela Popelina/Oxford"},
            {"insumo_match": ["botón", "boton"], "qty_per_unit": 7.0, "unit": "piezas", "label": "Botones camiseros"},
            {"insumo_match": ["hilo"], "qty_per_unit": 0.03, "unit": "conos", "label": "Hilo poliéster"},
        ],
    },
    {
        "rule_id": "BOM-OVEROL",
        "keywords": ["overol", "industrial", "ignífugo", "ignifugo", "trabajo"],
        "requirements": [
            {"insumo_match": ["ripstop", "ignífugo", "ignifugo", "drill"], "qty_per_unit": 2.6, "unit": "metros", "label": "Tela pesada / Ignífuga"},
            {"insumo_match": ["cinta", "reflectiva"], "qty_per_unit": 1.2, "unit": "metros", "label": "Cinta reflectiva 3M"},
            {"insumo_match": ["cierre"], "qty_per_unit": 1.0, "unit": "piezas", "label": "Cierre reforzado"},
            {"insumo_match": ["hilo"], "qty_per_unit": 0.06, "unit": "conos", "label": "Hilo calibre pesado"},
        ],
    },
    {
        "rule_id": "BOM-DEPORTIVO",
        "keywords": ["canguro", "deportivo", "polera", "buzo"],
        "requirements": [
            {"insumo_match": ["algodón", "algodon", "jersey", "franela", "drill"], "qty_per_unit": 1.5, "unit": "metros", "label": "Tela deportiva/algodón"},
            {"insumo_match": ["hilo"], "qty_per_unit": 0.04, "unit": "conos", "label": "Hilo poliéster"},
        ],
    },
]


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _fuzzy_stock_proximity(stock: float, min_qty: float) -> float:
    """
    Función de pertenencia difusa para proximidad al stock mínimo (0 a 100).
    - stock <= min_qty -> riesgo máximo (~85-100)
    - stock entre 1x y 3x min_qty -> transición suave preventiva
    - stock > 5x min_qty -> riesgo cercano a 0
    """
    safe_min = max(float(min_qty or 10.0), 1.0)
    ratio = float(stock) / safe_min
    if ratio <= 0.5:
        return 100.0
    if ratio <= 1.0:
        return 85.0 + (1.0 - ratio) * 30.0
    if ratio <= 2.5:
        return 85.0 - ((ratio - 1.0) / 1.5) * 45.0
    if ratio <= 6.0:
        return 40.0 - ((ratio - 2.5) / 3.5) * 30.0
    return 10.0


def _fuzzy_demand_pressure(stock: float, committed_demand: float) -> float:
    """
    Función de pertenencia difusa para presión de demanda del Taller MRP (0 a 100).
    """
    if committed_demand <= 0:
        return 5.0
    coverage = float(stock) / max(committed_demand, 0.01)
    if coverage < 0.75:
        return 100.0
    if coverage < 1.0:
        return 82.0 + (1.0 - coverage) * 72.0
    if coverage < 1.5:
        return 52.0 + (1.5 - coverage) * 60.0
    if coverage < 2.5:
        return 20.0 + (2.5 - coverage) * 32.0
    return 10.0


def _match_insumo(insumos: List[Dict[str, Any]], keywords: List[str]) -> Optional[Dict[str, Any]]:
    for ins in insumos:
        name_l = ins["name"].lower()
        if any(k in name_l for k in keywords):
            return ins
    return None


def _find_bom_for_product(product_name: str) -> Dict[str, Any]:
    name_l = (product_name or "").lower()
    for rule in TEXTILE_BOM_RULES:
        if any(k in name_l for k in rule["keywords"]):
            return rule
    return TEXTILE_BOM_RULES[0]


def run_intelligent_inference(
    insumos: List[Dict[str, Any]],
    production_orders: List[Dict[str, Any]],
    sales_orders: List[Dict[str, Any]],
    simulated_order: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Ejecuta el motor de inferencia inteligente sobre el estado actual del ERP
    (y opcionalmente sobre una orden simulada What-If).
    """
    working_orders = list(production_orders)
    if simulated_order and int(simulated_order.get("quantity", 0)) > 0:
        working_orders.append({
            "id": 999,
            "name": "SIM-WHATIF-001",
            "product_name": simulated_order.get("product_name", "Uniforme Escolar Completo"),
            "partner_name": simulated_order.get("partner_name", "Simulación Defensa"),
            "quantity": int(simulated_order.get("quantity", 100)),
            "state": "corte",
            "responsible": "Simulador Inteligente What-If",
            "is_simulated": True,
        })

    # 1. Calcular demanda comprometida por insumo mediante Forward Chaining sobre órdenes MRP activas
    demand_by_insumo: Dict[int, Dict[str, Any]] = {
        ins["id"]: {"committed_qty": 0.0, "orders": [], "missing_materials": []}
        for ins in insumos
    }
    unmatched_bottlenecks: List[Dict[str, Any]] = []

    for order in working_orders:
        state = (order.get("state") or "").lower()
        if state in ("terminado", "cancelado"):
            continue
        # Las órdenes ya avanzadas en bordado/control consumieron tela en corte; ponderamos el consumo restante
        stage_factor = 1.0 if state in ("corte", "pendiente") else 0.55 if state == "confeccion" else 0.2
        qty = float(order.get("quantity", 0))
        bom = _find_bom_for_product(order.get("product_name", ""))

        for req in bom["requirements"]:
            needed = round(qty * req["qty_per_unit"] * stage_factor, 2)
            matched = _match_insumo(insumos, req["insumo_match"])
            if matched:
                entry = demand_by_insumo[matched["id"]]
                entry["committed_qty"] = round(entry["committed_qty"] + needed, 2)
                entry["orders"].append({
                    "order_name": order.get("name"),
                    "product_name": order.get("product_name"),
                    "needed": needed,
                    "is_simulated": bool(order.get("is_simulated")),
                })
            else:
                unmatched_bottlenecks.append({
                    "order_name": order.get("name"),
                    "product_name": order.get("product_name"),
                    "missing_label": req["label"],
                    "needed": needed,
                    "unit": req["unit"],
                    "rule_id": bom["rule_id"],
                })

    alerts: List[Dict[str, Any]] = []
    insumo_diagnostics: List[Dict[str, Any]] = []

    # 2. Evaluación Fuzzy + Reglas de Inferencia por cada insumo en inventario
    for ins in insumos:
        ins_id = ins["id"]
        stock = float(ins.get("stock_quantity", 0.0))
        min_qty = float(ins.get("min_quantity", 10.0))
        unit = ins.get("unit_measure", "metros")
        demand_info = demand_by_insumo[ins_id]
        committed = float(demand_info["committed_qty"])

        # Burn-rate diario estimado (taller activo promedio ~18 días hábiles por ciclo + operación base)
        daily_burn = max(committed / 12.0, min_qty * 0.08, 0.5)
        days_of_supply = round(stock / daily_burn, 1) if daily_burn > 0 else 999.0
        projected_remaining = round(stock - committed, 2)

        # Grados difusos
        prox_score = _fuzzy_stock_proximity(stock, min_qty)
        demand_score = _fuzzy_demand_pressure(stock, committed)
        days_score = 95.0 if days_of_supply <= 5 else 70.0 if days_of_supply <= 12 else 35.0 if days_of_supply <= 25 else 10.0

        # Score compuesto multicriterio (0-100)
        risk_score = round(_clamp(prox_score * 0.35 + demand_score * 0.45 + days_score * 0.20), 1)

        triggered_rules: List[str] = []
        severity = "OPTIMO"

        if stock <= min_qty:
            triggered_rules.append("R1: Ruptura de Umbral Mínimo (stock <= mínimo)")
        if projected_remaining < 0:
            triggered_rules.append("R2: Déficit Proyectado MRP (demanda comprometida supera stock disponible)")
        elif committed > 0 and projected_remaining < min_qty * 1.5:
            triggered_rules.append("R3: Riesgo de Cobertura Post-Lote (saldo proyectado cae bajo margen de seguridad)")
        if days_of_supply <= 14:
            triggered_rules.append(f"R4: Ventana Crítica de Reposición ({days_of_supply} días de cobertura)")

        if risk_score >= 70 or projected_remaining < 0 or stock <= min_qty:
            severity = "CRITICA"
        elif risk_score >= 40 or len(triggered_rules) > 0:
            severity = "PREVENTIVA"

        # Cantidad óptima sugerida de compra (EOQ heurístico + 25% colchón de seguridad)
        recommended_buy = 0.0
        if severity in ("CRITICA", "PREVENTIVA"):
            target_stock = max(committed * 1.25, min_qty * 3.0)
            recommended_buy = round(max(target_stock - stock, min_qty), 0)

        insumo_diagnostics.append({
            "insumo_id": ins_id,
            "name": ins["name"],
            "stock": stock,
            "min_quantity": min_qty,
            "unit": unit,
            "committed_demand": committed,
            "projected_remaining": projected_remaining,
            "days_of_supply": days_of_supply,
            "risk_score": risk_score,
            "severity": severity,
            "recommended_buy": recommended_buy,
        })

        if severity in ("CRITICA", "PREVENTIVA"):
            order_names = ", ".join(sorted({o["order_name"] for o in demand_info["orders"]})) or "Consumo operativo base"
            alerts.append({
                "id": f"AI-INS-{ins_id}",
                "insumo_id": ins_id,
                "type": "PREDICCION_DESABASTECIMIENTO",
                "severity": severity,
                "score": risk_score,
                "title": f"{'Riesgo Crítico' if severity == 'CRITICA' else 'Alerta Preventiva'}: {ins['name']}",
                "summary": (
                    f"Stock actual: {stock:g} {unit}. Demanda comprometida en taller ({order_names}): "
                    f"{committed:g} {unit}. Cobertura estimada: {days_of_supply} días."
                ),
                "inference_trace": triggered_rules or ["R5: Presión combinada de inventario y demanda difusa"],
                "recommendation": f"Reabastecer +{int(recommended_buy)} {unit} para cubrir producción activa y mantener margen de seguridad del 25%.",
                "action_label": f"Reponer +{int(recommended_buy)} {unit}",
                "suggested_restock": recommended_buy,
                "unit": unit,
            })

    # 3. Regla R6: Detección de Insumos Faltantes / Sin Registro para Lotes Activos
    if unmatched_bottlenecks:
        grouped: Dict[str, Dict[str, Any]] = {}
        for b in unmatched_bottlenecks:
            key = b["missing_label"]
            if key not in grouped:
                grouped[key] = {"label": key, "needed": 0.0, "unit": b["unit"], "orders": set(), "rule_id": b["rule_id"]}
            grouped[key]["needed"] = round(grouped[key]["needed"] + b["needed"], 1)
            grouped[key]["orders"].add(b["order_name"])

        for idx, (_, info) in enumerate(grouped.items(), start=1):
            orders_str = ", ".join(sorted(info["orders"]))
            alerts.append({
                "id": f"AI-BOT-{idx}",
                "insumo_id": None,
                "type": "CUELLO_DE_BOTELLA_MRP",
                "severity": "CRITICA",
                "score": 88.0,
                "title": f"Insumo Sin Stock Registrado: {info['label']}",
                "summary": (
                    f"El motor BOM ({info['rule_id']}) detectó que los lotes {orders_str} requieren "
                    f"~{info['needed']} {info['unit']} de '{info['label']}', pero no existe un rollo/insumo activo compatible en Supabase."
                ),
                "inference_trace": [
                    f"R6: Regla de integridad BOM ({info['rule_id']}) -> Insumo requerido ausente en almacén",
                    "R7: Riesgo de parada en línea de confección pesada",
                ],
                "recommendation": f"Registrar e ingresar al menos {math.ceil(info['needed'] * 1.15)} {info['unit']} de '{info['label']}' en Inventario antes de avanzar de estación.",
                "action_label": "Ir a Inventario",
                "suggested_restock": math.ceil(info['needed'] * 1.15),
                "unit": info["unit"],
            })

    # 4. Regla R8: Inteligencia Comercial & Priorización de Flujo (Ventas vs Taller)
    total_sales_bs = sum(float(s.get("amount_total", 0)) for s in sales_orders)
    if sales_orders:
        top_order = max(sales_orders, key=lambda x: float(x.get("amount_total", 0)))
        top_val = float(top_order.get("amount_total", 0))
        concentration = round((top_val / total_sales_bs) * 100, 1) if total_sales_bs > 0 else 0
        if concentration >= 40:
            alerts.append({
                "id": "AI-COM-1",
                "insumo_id": None,
                "type": "INTELIGENCIA_COMERCIAL",
                "severity": "OPORTUNIDAD",
                "score": 55.0,
                "title": f"Priorización Estratégica: {top_order.get('partner_name')}",
                "summary": (
                    f"El pedido {top_order.get('name')} concentra el {concentration}% de los ingresos activos "
                    f"(Bs. {top_val:,.2f} de Bs. {total_sales_bs:,.2f})."
                ),
                "inference_trace": [
                    "R8: Regla Pareto de Concentración Comercial (>40% del ingreso en un solo contrato)",
                    "R9: Asignar prioridad 'Urgente' en taller para asegurar flujo de caja",
                ],
                "recommendation": "Priorizar inspección de insumos y estación de bordado/costura para garantizar entrega sin penalidades.",
                "action_label": "Ver Taller MRP",
                "suggested_restock": 0,
                "unit": "",
            })

    # Ordenar alertas por score descendente
    alerts.sort(key=lambda a: a["score"], reverse=True)

    critical_count = sum(1 for a in alerts if a["severity"] == "CRITICA")
    preventive_count = sum(1 for a in alerts if a["severity"] == "PREVENTIVA")
    opportunity_count = sum(1 for a in alerts if a["severity"] == "OPORTUNIDAD")

    # Índice de Salud Operativa de la Planta (100 - penalización ponderada)
    avg_top_risk = (
        sum(d["risk_score"] for d in sorted(insumo_diagnostics, key=lambda x: x["risk_score"], reverse=True)[:3])
        / max(min(len(insumo_diagnostics), 3), 1)
    )
    plant_health = round(_clamp(100.0 - (avg_top_risk * 0.55) - (critical_count * 6.0)), 1)

    return {
        "engine": "Maquiser AI-DSS v1.0 (Reglas Difusas + Forward Chaining MRP)",
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "is_simulation": bool(simulated_order and int(simulated_order.get("quantity", 0)) > 0),
        "metrics": {
            "plant_health_index": plant_health,
            "total_alerts": len(alerts),
            "critical_count": critical_count,
            "preventive_count": preventive_count,
            "opportunity_count": opportunity_count,
            "analyzed_insumos": len(insumos),
            "analyzed_orders": len(working_orders),
        },
        "alerts": alerts,
        "insumo_diagnostics": sorted(insumo_diagnostics, key=lambda x: x["risk_score"], reverse=True),
    }
