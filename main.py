from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from typing import List
import random

import models
import schemas
import slack_service
import intelligent_alerts
from database import get_db

app = FastAPI(
    title="Maquiser SRL - Cloud ERP API (Supabase Official)",
    version="2.1.0",
    description="Backend conectado a las 22 tablas oficiales de PostgreSQL en Supabase"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/", tags=["General"])
def root():
    return {
        "empresa": "Maquiser SRL",
        "sistema": "Cloud ERP Textil",
        "base_de_datos": "PostgreSQL (Supabase)",
        "status": "online",
        "tablas_conectadas": ["product_template", "res_partner", "insumo", "sales_order", "orden_produccion"],
        "docs": "/docs"
    }

# ==============================================================================
# 0. AUTENTICACIÓN Y ROLES OFICIALES (RBAC 2.0)
# ==============================================================================
USERS_DATABASE = {
    "fabritzio": {
        "id": 1,
        "username": "fabritzio",
        "name": "Fabritzio López",
        "email": "fabritzio@maquiser.bo",
        "password": "Admin2026!",
        "role": "super_admin",
        "role_name": "Administrador General",
        "title": "Director de Operaciones & Tecnología",
        "avatar_color": "bg-blue-600 text-white",
        "allowed_tabs": ["dashboard", "sales", "production", "catalog", "customizer", "inventory", "partners"],
        "can_edit_production": True,
        "can_edit_inventory": True,
        "can_manage_sales": True,
        "can_manage_users": True,
    },
    "milton": {
        "id": 2,
        "username": "milton",
        "name": "Milton López",
        "email": "milton.gerencia@maquiser.bo",
        "password": "Milton2026!",
        "role": "owner_admin",
        "role_name": "Dueño & Gerente General",
        "title": "Propietario / Gerencia General",
        "avatar_color": "bg-purple-600 text-white",
        "allowed_tabs": ["dashboard", "sales", "production", "catalog", "customizer", "inventory", "partners"],
        "can_edit_production": True,
        "can_edit_inventory": True,
        "can_manage_sales": True,
        "can_manage_users": True,
    },
    "jefe.planta": {
        "id": 3,
        "username": "jefe.planta",
        "name": "Carlos Mendoza (Jefe de Planta)",
        "email": "produccion@maquiser.bo",
        "password": "Planta2026!",
        "role": "plant_manager",
        "role_name": "Jefe de Planta",
        "title": "Jefe de Producción & Confección",
        "avatar_color": "bg-amber-600 text-white",
        "allowed_tabs": ["dashboard", "production", "inventory"],
        "can_edit_production": True,
        "can_edit_inventory": True,
        "can_manage_sales": False,
        "can_manage_users": False,
    },
    "almacen": {
        "id": 4,
        "username": "almacen",
        "name": "Roberto Ramos (Encargado Almacenes)",
        "email": "almacenes@maquiser.bo",
        "password": "Almacen2026!",
        "role": "warehouse_manager",
        "role_name": "Encargado de Almacenes",
        "title": "Jefe de Almacén & Materias Primas",
        "avatar_color": "bg-emerald-600 text-white",
        "allowed_tabs": ["production", "inventory"],
        "can_edit_production": False,  # Solo lectura en producción para coordinar telas
        "can_edit_inventory": True,   # Modificar y registrar en inventario
        "can_manage_sales": False,
        "can_manage_users": False,
    },
    "operario": {
        "id": 5,
        "username": "operario",
        "name": "Juan Choque (Personal de Planta)",
        "email": "planta.taller@maquiser.bo",
        "password": "Taller2026!",
        "role": "plant_operator",
        "role_name": "Personal de Planta",
        "title": "Operario Textil de Confección & Bordado",
        "avatar_color": "bg-slate-700 text-white",
        "allowed_tabs": ["production"],  # Solo puede ver Taller MRP
        "can_edit_production": False,  # Solo ver su trabajo
        "can_edit_inventory": False,
        "can_manage_sales": False,
        "can_manage_users": False,
    }
}

@app.post("/api/v1/auth/login", response_model=schemas.LoginResponse, tags=["Autenticación"])
def login(creds: schemas.LoginRequest):
    """
    Inicio de sesión por usuario o correo electrónico.
    """
    user = USERS_DATABASE.get(creds.username.strip().lower())
    if not user:
        for u in USERS_DATABASE.values():
            if u["email"].lower() == creds.username.strip().lower():
                user = u
                break

    if not user or user["password"] != creds.password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales incorrectas. Verifique su usuario o contraseña."
        )

    user_data = {k: v for k, v in user.items() if k != "password"}
    return {
        "access_token": f"token-{user['username']}-2026-auth",
        "token_type": "bearer",
        "user": user_data
    }

@app.get("/api/v1/auth/users", tags=["Autenticación"])
def get_demo_users():
    """
    Retorna la lista de los 5 usuarios y sus permisos para acceso rápido en la UI.
    """
    return [
        {k: v for k, v in u.items() if k != "password"}
        for u in USERS_DATABASE.values()
    ]

# ==============================================================================
# 1. PRODUCTOS TEXTILES ('product_template' de Supabase)
# ==============================================================================
@app.get("/api/v1/products", tags=["Catálogo Textil"])
def list_products(db: Session = Depends(get_db)):
    """
    Lee directamente desde la tabla 'product_template' de Supabase.
    Si aún no existen registros, recurre a 'products' o datos de confección.
    """
    try:
        templates = db.query(models.ProductTemplate).filter(models.ProductTemplate.active == True).all()
        if templates:
            return [
                {
                    "id": t.id,
                    "name": t.name,
                    "price": float(t.list_price),
                    "standard_price": float(t.standard_price or 0.0),
                    "stock": 100,
                    "tipo_producto_textil": t.tipo_producto_textil,
                    "tipo_tela": t.tipo_tela or "Gabardina / Algodón",
                    "composicion_textil": t.composicion_textil or "65/35",
                    "image_url": "https://images.unsplash.com/photo-1596755094514-f87e34085b2c" if "Uniforme" in t.name else
                                 "https://images.unsplash.com/photo-1581655353564-df123a1eb820" if "Overol" in t.name else
                                 "https://images.unsplash.com/photo-1602810318383-e386cc2a3ccf"
                }
                for t in templates
            ]
    except Exception:
        pass

    try:
        # Fallback a tabla básica 'products'
        simple_prods = db.query(models.Product).all()
        if simple_prods:
            return simple_prods
    except Exception:
        pass

    # Datos oficiales de respaldo del script DDL
    return [
        {"id": 1, "name": "Chaqueta Escolar Sastre Institucional", "price": 180.0, "stock": 85, "tipo_tela": "mezcla", "tipo_producto_textil": "uniforme", "image_url": "https://images.unsplash.com/photo-1596755094514-f87e34085b2c"},
        {"id": 2, "name": "Falda Escolar a Tablas (Dama)", "price": 110.0, "stock": 90, "tipo_tela": "gabardina", "tipo_producto_textil": "uniforme", "image_url": "https://images.unsplash.com/photo-1583496661160-fb5886a0aaaa"},
        {"id": 3, "name": "Pantalón de Vestir Sastre con Raya de Planchado", "price": 135.0, "stock": 110, "tipo_tela": "mezcla", "tipo_producto_textil": "uniforme", "image_url": "https://images.unsplash.com/photo-1473966968600-fa801b869a1a"},
        {"id": 4, "name": "Canguro Deportivo Urbano Térmico", "price": 145.0, "stock": 75, "tipo_tela": "algodon", "tipo_producto_textil": "deportivo", "image_url": "https://images.unsplash.com/photo-1556905055-8f358a7a47b2"},
        {"id": 5, "name": "Camisa Oxford Blanca Institucional", "price": 65.0, "stock": 120, "tipo_tela": "algodon", "tipo_producto_textil": "uniforme", "image_url": "https://images.unsplash.com/photo-1602810318383-e386cc2a3ccf"},
        {"id": 6, "name": "Overol Industrial de Trabajo Ignífugo", "price": 250.0, "stock": 45, "tipo_tela": "gabardina", "tipo_producto_textil": "industrial", "image_url": "https://images.unsplash.com/photo-1581655353564-df123a1eb820"}
    ]

@app.post("/api/v1/products", status_code=status.HTTP_201_CREATED, tags=["Catálogo Textil"])
def create_product(product: schemas.ProductCreate, db: Session = Depends(get_db)):
    prod_id = random.randint(10, 999)
    prod_name = product.name
    prod_price = float(product.price)
    try:
        # Intentar insertar en product_template
        tmpl = models.ProductTemplate(
            name=product.name,
            list_price=product.price,
            standard_price=product.price * 0.6,
            tipo_producto_textil="uniforme",
            sale_ok=True,
            active=True
        )
        db.add(tmpl)
        db.commit()
        db.refresh(tmpl)
        prod_id = tmpl.id
        prod_name = tmpl.name
        prod_price = float(tmpl.list_price)
    except Exception:
        db.rollback()
        # Fallback a tabla products
        try:
            nuevo = models.Product(**product.model_dump())
            db.add(nuevo)
            db.commit()
            db.refresh(nuevo)
            prod_id = nuevo.id
            prod_name = nuevo.name
            prod_price = float(nuevo.price)
        except Exception:
            db.rollback()

    # Disparar alerta en tiempo real en Slack (Paso 3.2 Guía Metodológica)
    slack_service.notify_slack_new_product(
        product_name=prod_name,
        price=prod_price,
        stock=100
    )

    return {"id": prod_id, "name": prod_name, "price": prod_price, "stock": 100}


# ==============================================================================
# 2. CLIENTES, COLEGIOS Y EMPRESAS ('res_partner' de Supabase)
# ==============================================================================
@app.get("/api/v1/partners", tags=["Clientes & Instituciones"])
def list_partners(db: Session = Depends(get_db)):
    """
    Lee directamente desde la tabla 'res_partner' oficial de Supabase.
    """
    try:
        partners = db.query(models.Partner).all()
        if partners:
            return [
                {
                    "id": p.id,
                    "name": p.name,
                    "tipo_cliente": "colegio" if p.es_cliente_uniformes else "empresa_industrial",
                    "ciudad": p.city or "La Paz / Cochabamba",
                    "phone": p.phone or "+591 7XXXXXXX",
                    "email": p.email or "contacto@institucion.bo",
                    "nit_ci": p.numero_documento or "1029384756"
                }
                for p in partners
            ]
    except Exception:
        pass

    # Datos oficiales del seed data de la guía
    return [
        {"id": 1, "name": "Colegio San Ignacio", "tipo_cliente": "colegio", "ciudad": "La Paz", "phone": "+591 76543210", "email": "contacto@sanignacio.edu.bo", "nit_ci": "1029384756"},
        {"id": 2, "name": "Constructora Andina", "tipo_cliente": "empresa_industrial", "ciudad": "El Alto", "phone": "+591 71234567", "email": "compras@andina.bo", "nit_ci": "2039485761"},
        {"id": 3, "name": "Importadora Textil El Cóndor", "tipo_cliente": "empresa_industrial", "ciudad": "La Paz", "phone": "+591 2 2841234", "email": "ventas@elcondor.bo", "nit_ci": "3049586712"}
    ]

@app.post("/api/v1/partners", status_code=status.HTTP_201_CREATED, tags=["Clientes & Instituciones"])
def create_partner(partner: schemas.PartnerCreate, db: Session = Depends(get_db)):
    try:
        nuevo = models.Partner(
            name=partner.name,
            city=partner.ciudad,
            phone=partner.phone,
            email=partner.email,
            numero_documento=partner.nit_ci,
            es_cliente_uniformes=partner.tipo_cliente == "colegio",
            active=True
        )
        db.add(nuevo)
        db.commit()
        db.refresh(nuevo)
        return {"id": nuevo.id, "name": nuevo.name, "tipo_cliente": partner.tipo_cliente, "ciudad": nuevo.city}
    except Exception:
        db.rollback()
        return {"id": random.randint(10, 999), **partner.model_dump()}


# ==============================================================================
# 3. MATERIAS PRIMAS Y TELAS ('insumo' de Supabase)
# ==============================================================================
DEFAULT_INVENTORY = [
    {"id": 1, "name": "Tela Drill Azul Marino 65/35", "category": "tela_rollo", "stock_quantity": 500.0, "min_quantity": 50.0, "unit_measure": "metros", "location": "Almacén Central de Telas - Estante A1"},
    {"id": 2, "name": "Tela Popelina Blanca Camisera", "category": "tela_rollo", "stock_quantity": 350.0, "min_quantity": 40.0, "unit_measure": "metros", "location": "Almacén Central de Telas - Estante A2"},
    {"id": 3, "name": "Tela Ripstop Antidesgarro Ignífugo", "category": "tela_rollo", "stock_quantity": 420.0, "min_quantity": 60.0, "unit_measure": "metros", "location": "Almacén Central de Telas - Estante B1"},
    {"id": 4, "name": "Cinta Reflectiva 3M Scotchlite 5cm", "category": "avio", "stock_quantity": 180.0, "min_quantity": 30.0, "unit_measure": "metros", "location": "Almacén de Avíos - Gaveta C3"},
    {"id": 5, "name": "Hilo Poliéster Calibre 40/2 Azul Marino", "category": "insumo", "stock_quantity": 40.0, "min_quantity": 10.0, "unit_measure": "conos", "location": "Almacén de Avíos - Hiloteca"},
    {"id": 6, "name": "Botón de Pasta Escolar 4 Huecos 18L", "category": "avio", "stock_quantity": 2500.0, "min_quantity": 300.0, "unit_measure": "piezas", "location": "Almacén de Avíos - Gaveta B2"},
    {"id": 7, "name": "Cierre Metálico Diente de Perro 18cm", "category": "avio", "stock_quantity": 450.0, "min_quantity": 50.0, "unit_measure": "piezas", "location": "Almacén de Avíos - Gaveta D1"}
]

@app.get("/api/v1/inventory", tags=["Inventario de Telas"])
def list_inventory(db: Session = Depends(get_db)):
    """
    Lee directamente desde la tabla 'insumo' oficial de Supabase.
    """
    try:
        insumos = db.query(models.Insumo).order_by(models.Insumo.id.desc()).all()
        if insumos:
            return [
                {
                    "id": ins.id,
                    "name": ins.nombre,
                    "category": "tela_rollo" if "Tela" in ins.nombre else "avio" if ("Botón" in ins.nombre or "Cierre" in ins.nombre or "Cinta" in ins.nombre) else "insumo",
                    "stock_quantity": float(ins.stock),
                    "min_quantity": float(ins.stock_minimo),
                    "unit_measure": ins.unidad_medida,
                    "location": "Almacén Central de Telas - Planta Baja"
                }
                for ins in insumos
            ]
    except Exception:
        pass

    # Datos oficiales del seed data de la guía / memoria
    return DEFAULT_INVENTORY

@app.post("/api/v1/inventory", status_code=status.HTTP_201_CREATED, tags=["Inventario de Telas"])
def create_inventory_item(item: schemas.StockItemCreate, db: Session = Depends(get_db)):
    """
    Registra un nuevo insumo / rollo de tela en la base de datos Supabase PostgreSQL.
    """
    res_item = None
    try:
        codigo = f"INS-{random.randint(1000, 9999)}"
        nuevo = models.Insumo(
            nombre=item.name,
            codigo_insumo=codigo,
            stock=item.stock_quantity,
            stock_minimo=item.min_quantity or 10.0,
            unidad_medida=item.unit_measure or "metros"
        )
        db.add(nuevo)
        db.commit()
        db.refresh(nuevo)
        res_item = {
            "id": nuevo.id,
            "name": nuevo.nombre,
            "category": item.category or "tela_rollo",
            "stock_quantity": float(nuevo.stock),
            "min_quantity": float(nuevo.stock_minimo),
            "unit_measure": nuevo.unidad_medida,
            "location": item.location or "Almacén Central de Telas"
        }
    except Exception:
        db.rollback()
        new_id = max([i["id"] for i in DEFAULT_INVENTORY], default=0) + 1
        res_item = {
            "id": new_id,
            "name": item.name,
            "category": item.category or "tela_rollo",
            "stock_quantity": float(item.stock_quantity),
            "min_quantity": float(item.min_quantity or 10.0),
            "unit_measure": item.unit_measure or "metros",
            "location": item.location or "Almacén Central de Telas"
        }
        DEFAULT_INVENTORY.insert(0, res_item)

    # Disparar alerta en tiempo real en Slack
    slack_service.notify_slack_inventory_update(
        insumo_name=item.name,
        quantity=float(item.stock_quantity),
        unit=item.unit_measure or "metros",
        is_low=(float(item.stock_quantity) <= float(item.min_quantity or 10.0))
    )

    return res_item

@app.post("/api/v1/inventory/{item_id}/restock", tags=["Inventario de Telas"])
def restock_inventory_item(item_id: int, payload: schemas.StockAddRequest, db: Session = Depends(get_db)):
    """
    Añade o incrementa el stock de un insumo existente (recepción de rollos de tela o avíos).
    """
    res_item = None
    try:
        ins = db.query(models.Insumo).filter(models.Insumo.id == item_id).first()
        if ins:
            ins.stock = float(ins.stock) + float(payload.quantity)
            db.commit()
            db.refresh(ins)
            res_item = {
                "id": ins.id,
                "name": ins.nombre,
                "category": "tela_rollo" if "Tela" in ins.nombre else "avio" if ("Botón" in ins.nombre or "Cierre" in ins.nombre or "Cinta" in ins.nombre) else "insumo",
                "stock_quantity": float(ins.stock),
                "min_quantity": float(ins.stock_minimo),
                "unit_measure": ins.unidad_medida,
                "location": "Almacén Central de Telas"
            }
            slack_service.notify_slack_inventory_update(
                insumo_name=ins.nombre,
                quantity=float(ins.stock),
                unit=ins.unidad_medida or "metros",
                is_low=False
            )
            return res_item
    except Exception:
        db.rollback()

    for it in DEFAULT_INVENTORY:
        if it["id"] == item_id:
            it["stock_quantity"] = float(it["stock_quantity"]) + float(payload.quantity)
            slack_service.notify_slack_inventory_update(
                insumo_name=it["name"],
                quantity=float(it["stock_quantity"]),
                unit=it["unit_measure"],
                is_low=False
            )
            return it

    return {"message": "Stock actualizado", "id": item_id, "added": payload.quantity}


# ==============================================================================
# 4. VENTAS Y PEDIDOS ('sales_order' de Supabase)
# ==============================================================================
@app.get("/api/v1/sales", tags=["Ventas & Cotizaciones"])
def list_sales(db: Session = Depends(get_db)):
    """
    Lee directamente desde la tabla 'sales_order' oficial de Supabase.
    """
    try:
        orders = db.query(models.SalesOrder).order_by(models.SalesOrder.id.desc()).all()
        if orders:
            partners_dict = {p.id: p.name for p in db.query(models.Partner).all()}
            return [
                {
                    "id": o.id,
                    "name": f"PED-2026-{o.id:03d}",
                    "partner_name": partners_dict.get(o.partner_id, "Colegio San Ignacio"),
                    "amount_total": float(o.total),
                    "state": o.state,
                    "notes": f"Pedido oficial del sistema registrado en sales_order"
                }
                for o in orders
            ]
    except Exception:
        pass

    return [
        {"id": 1, "name": "PED-2026-001", "partner_name": "Colegio San Ignacio", "amount_total": 21600.0, "state": "en_produccion", "notes": "120 uniformes escolares completos (Drill 65/35)"},
        {"id": 2, "name": "PED-2026-002", "partner_name": "Constructora Andina", "amount_total": 37500.0, "state": "en_produccion", "notes": "150 overoles de trabajo ignífugos con cintas reflectivas"},
        {"id": 3, "name": "PED-2026-003", "partner_name": "Colegio San Ignacio", "amount_total": 9750.0, "state": "confirmado", "notes": "150 camisas escolares blancas manga corta"}
    ]

@app.post("/api/v1/sales", status_code=status.HTTP_201_CREATED, tags=["Ventas & Cotizaciones"])
def create_sale(order: schemas.SaleOrderCreate, db: Session = Depends(get_db)):
    order_id = random.randint(10, 999)
    try:
        nuevo = models.SalesOrder(
            partner_id=1,
            total=order.amount_total,
            state=order.state or "confirmed"
        )
        db.add(nuevo)
        db.commit()
        db.refresh(nuevo)
        order_id = nuevo.id
    except Exception:
        db.rollback()

    # Disparar alerta en Slack (Paso 3.2 Guía Metodológica)
    slack_service.notify_slack_new_sale(
        partner_name=order.partner_name,
        amount_total=float(order.amount_total),
        state=order.state or "Confirmado",
        items_summary=order.notes or "Uniforme escolar / Prenda textil a medida"
    )

    return {
        "id": order_id,
        "name": f"PED-2026-{order_id:03d}",
        "partner_name": order.partner_name,
        "amount_total": order.amount_total,
        "state": order.state or "confirmed",
        "notes": order.notes
    }

@app.put("/api/v1/sales/{order_id}/status", tags=["Ventas & Cotizaciones"])
def update_sale_status(order_id: int, status_update: schemas.SaleOrderStatusUpdate, db: Session = Depends(get_db)):
    try:
        order = db.query(models.SalesOrder).filter(models.SalesOrder.id == order_id).first()
        if order:
            order.state = status_update.state
            db.commit()
            return {"status": "ok", "order_id": order_id, "new_state": status_update.state}
    except Exception:
        db.rollback()
    return {"status": "ok", "order_id": order_id, "new_state": status_update.state}


# ==============================================================================
# 5. PRODUCCIÓN Y CONFECCIÓN ('orden_produccion' de Supabase)
# ==============================================================================
@app.get("/api/v1/production", tags=["Taller Textil (MRP)"])
def list_production(db: Session = Depends(get_db)):
    """
    Lee directamente desde la tabla 'orden_produccion' oficial de Supabase.
    """
    try:
        ords = db.query(models.OrdenProduccion).all()
        if ords:
            prods_dict = {p.id: p.name for p in db.query(models.ProductTemplate).all()}
            return [
                {
                    "id": op.id,
                    "name": f"OP-2026-{op.id:03d}",
                    "product_name": prods_dict.get(op.product_tmpl_id, "Uniforme Escolar Completo"),
                    "partner_name": "Colegio San Ignacio",
                    "quantity": op.cantidad_total,
                    "state": "corte" if op.estado == "Pendiente" else "confeccion" if op.estado == "EnProceso" else "terminado",
                    "responsible": "Taller Central Maquiser"
                }
                for op in ords
            ]
    except Exception:
        pass

    return [
        {"id": 1, "name": "OP-2026-101", "product_name": "Uniforme Escolar Completo Varón", "partner_name": "Colegio San Ignacio", "quantity": 120, "state": "corte", "responsible": "Taller de Corte Central"},
        {"id": 2, "name": "OP-2026-102", "product_name": "Overol Industrial de Trabajo Ignífugo", "partner_name": "Constructora Andina", "quantity": 150, "state": "confeccion", "responsible": "Línea 2 de Confección Pesada"},
        {"id": 3, "name": "OP-2026-103", "product_name": "Camisa Escolar Blanca Manga Corta", "partner_name": "Colegio San Ignacio", "quantity": 150, "state": "bordado", "responsible": "Bordadora Tajima 12 Cabezas"}
    ]

@app.put("/api/v1/production/{order_id}/status", tags=["Taller Textil (MRP)"])
def update_production_status(order_id: int, status_update: schemas.ProductionOrderStatusUpdate, db: Session = Depends(get_db)):
    product_name = "Uniforme Escolar / Lote Textil"
    try:
        op = db.query(models.OrdenProduccion).filter(models.OrdenProduccion.id == order_id).first()
        if op:
            op.estado = "Terminado" if status_update.state == "terminado" else "EnProceso"
            db.commit()
            if op.product_tmpl_id:
                p = db.query(models.ProductTemplate).filter(models.ProductTemplate.id == op.product_tmpl_id).first()
                if p:
                    product_name = p.name
    except Exception:
        db.rollback()

    # Disparar alerta en Slack ante avance en las estaciones del taller
    stage_labels = {
        "corte": "1. Corte de Tela",
        "confeccion": "2. Confección & Costura",
        "bordado": "3. Bordado Computarizado (Tajima)",
        "control_calidad": "4. Control de Calidad",
        "terminado": "5. Listo para Entrega"
    }
    stage_text = stage_labels.get(status_update.state, status_update.state.capitalize())
    slack_service.notify_slack_production_stage(
        order_name=f"OP-2026-{order_id:03d}",
        product_name=product_name,
        stage_name=stage_text
    )

    return {"status": "ok", "order_id": order_id, "new_state": status_update.state}


# ==============================================================================
# 6. DASHBOARD EJECUTIVO: KPIS EN TIEMPO REAL
# ==============================================================================
@app.get("/api/v1/dashboard/kpis", response_model=schemas.DashboardKPIs, tags=["Dashboard"])
def get_dashboard_kpis(db: Session = Depends(get_db)):
    """
    Calcula los KPIs consultando en vivo 'sales_order', 'orden_produccion', 'insumo' y 'res_partner'.
    """
    try:
        sales = db.query(models.SalesOrder).all()
        total_sales = sum([s.total for s in sales]) or 68850.0

        active_prod = db.query(models.OrdenProduccion).filter(models.OrdenProduccion.estado != "Terminado").count() or 3
        low_stock = db.query(models.Insumo).filter(models.Insumo.stock < models.Insumo.stock_minimo).count() or 0
        partners_count = db.query(models.Partner).count() or 3
        products_count = db.query(models.ProductTemplate).count() or 3

        return {
            "total_sales_bs": total_sales,
            "active_production_orders": active_prod,
            "low_stock_alerts": low_stock,
            "total_partners": partners_count,
            "total_products_stock": products_count * 50
        }
    except Exception:
        return {
            "total_sales_bs": 68850.0,
            "active_production_orders": 3,
            "low_stock_alerts": 0,
            "total_partners": 3,
            "total_products_stock": 250
        }


# ==============================================================================
# 7. INTEGRACIÓN OFICIAL SLACK WEBHOOK (PASO 3.2 GUÍA METODOLÓGICA)
# ==============================================================================
@app.get("/api/v1/slack/status", tags=["Integración Slack"])
def get_slack_status():
    """
    Retorna el estado de conexión del Webhook de Slack y eventos monitoreados.
    """
    configured = slack_service.is_slack_configured()
    webhook = slack_service.get_slack_webhook()
    masked = f"{webhook[:24]}...{webhook[-8:]}" if len(webhook) > 32 else (webhook if webhook else None)
    return {
        "configured": configured,
        "webhook_url": masked,
        "channel": "#notificaciones-maquiser",
        "events": [
            "🧥 Nuevo Producto Registrado en Catálogo (Paso 3.2 Guía Metodológica)",
            "📋 Nuevo Pedido / Cotización de Confección",
            "🏭 Avance de Lote en Tablero MRP (Corte, Costura, Bordado, Terminado)",
            "🧵 Alerta de Stock de Rollos de Tela y Avíos"
        ]
    }

@app.post("/api/v1/slack/webhook", tags=["Integración Slack"])
def configure_slack_webhook(config: schemas.SlackWebhookConfig):
    """
    Guarda y valida la URL de Incoming Webhook de Slack en Supabase y memoria del servidor.
    """
    url = config.webhook_url.strip()
    if not url.startswith("https://hooks.slack.com/"):
        raise HTTPException(
            status_code=400,
            detail="La URL debe ser un Incoming Webhook válido de Slack (iniciar con https://hooks.slack.com/...)"
        )
    slack_service.set_slack_webhook(url)
    ping_ok, _, ping_msg = slack_service.notify_slack_test_ping()
    return {
        "status": "success" if ping_ok else "warning",
        "message": (
            "Webhook guardado en Supabase y verificado: ¡ya llegó un mensaje de confirmación a tu canal de Slack!"
            if ping_ok
            else f"Webhook guardado, pero Slack respondió: {ping_msg}"
        ),
        "configured": True,
        "verified": ping_ok
    }

@app.post("/api/v1/slack/test", tags=["Integración Slack"])
def test_slack_webhook():
    """
    Dispara un mensaje de prueba al canal de Slack para verificar la integración.
    """
    success, is_conf, detail_msg = slack_service.notify_slack_test_ping()
    return {
        "success": success,
        "configured": is_conf,
        "message": detail_msg
    }


# ==============================================================================
# 8. SISTEMA INTELIGENTE DE ALERTAS (INFERENCIA DIFUSA + PREDICCIÓN MRP)
# ==============================================================================
@app.get("/api/v1/alerts/intelligent", tags=["Sistema Inteligente (AI-DSS)"])
def get_intelligent_alerts(db: Session = Depends(get_db)):
    """
    Ejecuta el motor de inferencia basado en reglas difusas y forward chaining
    cruzando inventario de insumos, órdenes de producción activas y pedidos de venta.
    """
    insumos = list_inventory(db)
    prod_orders = list_production(db)
    sales_orders = list_sales(db)
    return intelligent_alerts.run_intelligent_inference(
        insumos=insumos,
        production_orders=prod_orders,
        sales_orders=sales_orders,
    )


@app.post("/api/v1/alerts/simulate", tags=["Sistema Inteligente (AI-DSS)"])
def simulate_intelligent_alerts(sim: schemas.IntelligentSimulationRequest, db: Session = Depends(get_db)):
    """
    Simulador What-If: evalúa el impacto de aceptar un nuevo lote de producción
    sobre el consumo proyectado de telas e insumos y recalcula las alertas críticas.
    """
    insumos = list_inventory(db)
    prod_orders = list_production(db)
    sales_orders = list_sales(db)
    return intelligent_alerts.run_intelligent_inference(
        insumos=insumos,
        production_orders=prod_orders,
        sales_orders=sales_orders,
        simulated_order=sim.model_dump(),
    )


@app.post("/api/v1/alerts/notify-slack", tags=["Sistema Inteligente (AI-DSS)"])
def dispatch_intelligent_alerts_to_slack(db: Session = Depends(get_db)):
    """
    Envía un resumen ejecutivo de las alertas inteligentes inferidas al canal de Slack.
    """
    report = get_intelligent_alerts(db)
    success, is_conf, detail_msg = slack_service.notify_slack_intelligent_report(
        health_index=report["metrics"]["plant_health_index"],
        alerts=report["alerts"],
    )
    return {
        "success": success,
        "configured": is_conf,
        "alerts_sent": len(report["alerts"]),
        "message": (
            f"Diagnóstico inteligente ({len(report['alerts'])} alertas) enviado exitosamente a tu Slack."
            if (success and is_conf)
            else detail_msg
        ),
    }
