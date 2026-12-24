"""
NOIRÉ COFFEE — Independent Full-Stack FastAPI Backend (Port 3001)
Serves REST APIs (Auth, Menu, Ordering, Reservations, Reviews, Newsletter, Contact, Admin RBAC)
+ SEO endpoints (robots.txt, sitemap.xml) + Static WebP Assets + Editorial Frontend.
"""

import json
import secrets
import sys
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BASE_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from database.db import get_connection, init_db
from shared.utilities.core_security import (
    SlidingWindowRateLimiter,
    create_token,
    decode_token,
    extract_token,
    hash_password,
    require_admin,
    require_user,
    sanitize_text,
    set_auth_cookie,
    verify_password,
)

init_db()

app = FastAPI(title="NOIRÉ COFFEE API", version="1.0.0")

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response
rate_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60)

SIZE_SURCHARGE = {"Short": 0.0, "Regular": 0.0, "Tall": 0.75, "Grande": 1.50}
MILK_SURCHARGE = {"None": 0.0, "Whole": 0.0, "Oat": 0.85, "Almond": 0.85, "Soy": 0.75}
ADDON_PRICES = {
    "Extra Shot": 1.50,
    "Madagascar Vanilla": 0.90,
    "Raw Honey": 0.75,
    "Cold Foam": 1.25,
    "Cinnamon Dust": 0.40,
}

# Mount optimized WebP assets & frontend static files
app.mount("/images", StaticFiles(directory=str(BASE_DIR / "public" / "images")), name="images")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "frontend")), name="static")


# ---------------- Pydantic Schemas ----------------

class RegisterIn(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=8, max_length=128)
    phone: str = Field("", max_length=40)


class LoginIn(BaseModel):
    email: str
    password: str


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(..., ge=1, le=50)
    size: str = "Regular"
    milk: str = "None"
    addons: List[str] = Field(default_factory=list)


class OrderCreateIn(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=120)
    customer_email: str = Field(..., min_length=5, max_length=180)
    customer_phone: str = Field("", max_length=40)
    fulfillment_type: str = Field(..., pattern="^(DINE_IN|TAKEAWAY|DELIVERY)$")
    delivery_address: str = Field("", max_length=300)
    table_number: str = Field("", max_length=20)
    coupon_code: str = Field("", max_length=40)
    notes: str = Field("", max_length=500)
    items: List[OrderItemIn] = Field(..., min_length=1)


class ReservationIn(BaseModel):
    guest_name: str = Field(..., min_length=2, max_length=120)
    guest_email: str = Field(..., min_length=5, max_length=180)
    guest_phone: str = Field("", max_length=40)
    reservation_date: str = Field(..., min_length=8, max_length=20)
    reservation_time: str = Field(..., min_length=4, max_length=10)
    party_size: int = Field(..., ge=1, le=12)
    seating_area: str = Field("Main Lounge", max_length=80)
    special_requests: str = Field("", max_length=400)


class ReviewIn(BaseModel):
    product_id: Optional[int] = None
    author_name: str = Field(..., min_length=2, max_length=80)
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(..., min_length=5, max_length=800)


class NewsletterIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=180)


class ContactIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=180)
    subject: str = Field(..., min_length=2, max_length=160)
    message: str = Field(..., min_length=5, max_length=2000)


class AdminProductIn(BaseModel):
    category_id: int
    name: str = Field(..., min_length=2, max_length=120)
    slug: str = Field(..., min_length=2, max_length=120)
    description: str = Field(..., min_length=5, max_length=1000)
    tasting_notes: str = ""
    origin: str = ""
    roast_level: int = Field(3, ge=1, le=5)
    base_price: float = Field(..., ge=0.5)
    image_url: str = "/images/coffee_01.webp"
    badge: str = ""
    is_beverage: int = 1
    stock: int = Field(50, ge=0)


class AdminOrderStatusIn(BaseModel):
    status: str = Field(..., pattern="^(PENDING|CONFIRMED|PREPARING|READY|COMPLETED|CANCELLED)$")
    tracking_code: Optional[str] = None


# ---------------- Auth Endpoints ----------------

@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterIn, request: Request, response: Response):
    rate_limiter.check(request.client.host if request.client else "local")
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        pw_hash = hash_password(payload.password)
        cur = conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role, phone) VALUES (?, ?, ?, 'CUSTOMER', ?)",
            (sanitize_text(payload.full_name, 120), email, pw_hash, sanitize_text(payload.phone, 40)),
        )
        conn.commit()
        user_id = cur.lastrowid
        token = create_token({"sub": user_id, "email": email, "role": "CUSTOMER", "name": sanitize_text(payload.full_name, 120)})
        set_auth_cookie(response, token, "noire_session")
        return {"user": {"id": user_id, "full_name": sanitize_text(payload.full_name, 120), "email": email, "role": "CUSTOMER"}, "token": token}
    finally:
        conn.close()


@app.post("/api/auth/login")
def login(payload: LoginIn, request: Request, response: Response):
    rate_limiter.check(request.client.host if request.client else "local")
    email = payload.email.strip().lower()
    conn = get_connection()
    try:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        token = create_token({"sub": user["id"], "email": user["email"], "role": user["role"], "name": user["full_name"]})
        set_auth_cookie(response, token, "noire_session")
        return {
            "user": {"id": user["id"], "full_name": user["full_name"], "email": user["email"], "role": user["role"]},
            "token": token,
        }
    finally:
        conn.close()


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie("noire_session", path="/")
    return {"status": "logged_out"}



@app.get("/api/auth/session")
def get_session(request: Request):
    try:
        user = require_user(request, "noire_session")
        return {"authenticated": True, "user": user}
    except HTTPException:
        return {"authenticated": False, "user": None}

@app.get("/api/auth/me")
def me(request: Request):
    user = require_user(request, "noire_session")
    return {"user": user}


# ---------------- Catalog & Menu ----------------

@app.get("/api/categories")
def list_categories():
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM categories ORDER BY id").fetchall()
        return {"categories": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/products")
def list_products(
    category: Optional[str] = None,
    q: Optional[str] = None,
    badge: Optional[str] = None,
    sort: Optional[str] = Query(default="featured"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=200),
):
    conn = get_connection()
    try:
        where_sql = """
            FROM products p
            JOIN categories c ON c.id = p.category_id
            WHERE p.is_active = 1
        """
        params = []
        if category and category != "all":
            where_sql += " AND c.slug = ?"
            params.append(category)
        if badge:
            where_sql += " AND p.badge = ?"
            params.append(badge)
        if q:
            like = f"%{q.strip()}%"
            where_sql += " AND (p.name LIKE ? OR p.name_fa LIKE ? OR p.description LIKE ? OR p.description_fa LIKE ? OR p.tasting_notes LIKE ? OR p.origin LIKE ? OR p.sku LIKE ?)"
            params.extend([like, like, like, like, like, like, like])
        total = conn.execute("SELECT COUNT(*) " + where_sql, params).fetchone()[0]
        order_map = {
            "featured": "p.id ASC",
            "price_asc": "p.base_price ASC",
            "price_desc": "p.base_price DESC",
            "name_asc": "p.name ASC",
        }
        offset = (page - 1) * limit
        sql = f"SELECT p.*, c.name AS category_name, c.slug AS category_slug {where_sql} ORDER BY {order_map.get(sort, 'p.id ASC')} LIMIT ? OFFSET ?"
        rows = conn.execute(sql, params + [limit, offset]).fetchall()
        total_pages = max(1, (total + limit - 1) // limit)
        return {
            "products": [dict(r) for r in rows],
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
            "modifiers": {"sizes": SIZE_SURCHARGE, "milks": MILK_SURCHARGE, "addons": ADDON_PRICES},
        }
    finally:
        conn.close()


@app.get("/api/products/{slug}")
def get_product(slug: str):
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT p.*, c.name AS category_name, c.slug AS category_slug
               FROM products p JOIN categories c ON c.id = p.category_id
               WHERE p.slug = ? AND p.is_active = 1""",
            (slug,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Product not found.")
        revs = conn.execute("SELECT * FROM reviews WHERE product_id = ? ORDER BY id DESC", (row["id"],)).fetchall()
        return {
            "product": dict(row),
            "reviews": [dict(r) for r in revs],
            "modifiers": {"sizes": SIZE_SURCHARGE, "milks": MILK_SURCHARGE, "addons": ADDON_PRICES},
        }
    finally:
        conn.close()


# ---------------- Orders & Online Ordering ----------------

@app.post("/api/orders", status_code=201)
def create_order(payload: OrderCreateIn, request: Request):
    rate_limiter.check(request.client.host if request.client else "local")
    if "@" not in payload.customer_email:
        raise HTTPException(status_code=422, detail="Valid customer email is required.")
    if payload.fulfillment_type == "DELIVERY" and len(payload.delivery_address.strip()) < 5:
        raise HTTPException(status_code=422, detail="Delivery address is required for DELIVERY orders.")

    token = extract_token(request, "noire_session")
    user_payload = decode_token(token) if token else None
    user_id = user_payload.get("sub") if user_payload else None

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        subtotal = 0.0
        resolved_items = []
        for item in payload.items:
            prod = conn.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (item.product_id,)).fetchone()
            if not prod:
                raise HTTPException(status_code=404, detail=f"Product ID {item.product_id} not found.")
            if prod["stock"] < item.quantity:
                raise HTTPException(
                    status_code=409,
                    detail=f"Insufficient stock for {prod['name']}. Available: {prod['stock']}.",
                )
            size_add = SIZE_SURCHARGE.get(item.size, 0.0) if prod["is_beverage"] else 0.0
            milk_add = MILK_SURCHARGE.get(item.milk, 0.0) if prod["is_beverage"] else 0.0
            addon_total = sum(ADDON_PRICES.get(a, 0.0) for a in item.addons) if prod["is_beverage"] else 0.0
            unit_price = round(float(prod["base_price"]) + size_add + milk_add + addon_total, 2)
            line_total = round(unit_price * item.quantity, 2)
            subtotal = round(subtotal + line_total, 2)
            resolved_items.append((prod, item, unit_price, line_total))

        discount_amount = 0.0
        if payload.coupon_code.strip():
            coup = conn.execute(
                "SELECT * FROM coupons WHERE UPPER(code) = ? AND is_active = 1",
                (payload.coupon_code.strip().upper(),),
            ).fetchone()
            if not coup:
                raise HTTPException(status_code=422, detail="Invalid or expired coupon code.")
            discount_amount = round(subtotal * (float(coup["discount_percent"]) / 100.0), 2)

        delivery_fee = 4.50 if payload.fulfillment_type == "DELIVERY" and subtotal < 35.0 else 0.0
        total_amount = round(max(0.0, subtotal - discount_amount + delivery_fee), 2)
        order_number = f"NC-2026-{secrets.randbelow(9000) + 1000}"
        tracking_code = f"TRK-{secrets.token_hex(3).upper()}"

        cur = conn.execute(
            """INSERT INTO orders
            (order_number, user_id, customer_name, customer_email, customer_phone, fulfillment_type,
             delivery_address, table_number, subtotal, discount_amount, delivery_fee, total_amount, status, tracking_code, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMED', ?, ?)""",
            (
                order_number,
                user_id,
                sanitize_text(payload.customer_name, 120),
                payload.customer_email.strip().lower(),
                sanitize_text(payload.customer_phone, 40),
                payload.fulfillment_type,
                sanitize_text(payload.delivery_address, 300),
                sanitize_text(payload.table_number, 20),
                subtotal,
                discount_amount,
                delivery_fee,
                total_amount,
                tracking_code,
                sanitize_text(payload.notes, 500),
            ),
        )
        order_id = cur.lastrowid

        for prod, item, unit_price, line_total in resolved_items:
            conn.execute(
                """INSERT INTO order_items
                (order_id, product_id, product_name, size, milk, addons_json, quantity, unit_price, line_total)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (order_id, prod["id"], prod["name"], item.size, item.milk, json.dumps(item.addons), item.quantity, unit_price, line_total),
            )
            conn.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (item.quantity, prod["id"]))

        conn.commit()
        return {
            "order": {
                "id": order_id,
                "order_number": order_number,
                "tracking_code": tracking_code,
                "fulfillment_type": payload.fulfillment_type,
                "subtotal": subtotal,
                "discount_amount": discount_amount,
                "delivery_fee": delivery_fee,
                "total_amount": total_amount,
                "status": "CONFIRMED",
            }
        }
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Order failed: {exc}")
    finally:
        conn.close()


@app.get("/api/orders/track/{order_number}")
def track_order(order_number: str):
    conn = get_connection()
    try:
        order = conn.execute("SELECT * FROM orders WHERE UPPER(order_number) = ?", (order_number.strip().upper(),)).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found.")
        items = conn.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
        return {"order": dict(order), "items": [dict(i) for i in items]}
    finally:
        conn.close()


@app.get("/api/orders/my")
def my_orders(request: Request):
    user = require_user(request, "noire_session")
    conn = get_connection()
    try:
        orders = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? OR LOWER(customer_email) = ? ORDER BY id DESC",
            (user["sub"], user["email"].lower()),
        ).fetchall()
        return {"orders": [dict(o) for o in orders]}
    finally:
        conn.close()


# ---------------- Reservations, Reviews, Newsletter, Contact ----------------

@app.post("/api/reservations", status_code=201)
def create_reservation(payload: ReservationIn, request: Request):
    rate_limiter.check(request.client.host if request.client else "local")
    if "@" not in payload.guest_email:
        raise HTTPException(status_code=422, detail="Valid guest email is required.")
    token = extract_token(request, "noire_session")
    user_payload = decode_token(token) if token else None
    code = f"RES-{secrets.randbelow(9000) + 1000}"
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO reservations
            (confirmation_code, user_id, guest_name, guest_email, guest_phone, reservation_date, reservation_time, party_size, seating_area, special_requests)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                code,
                user_payload.get("sub") if user_payload else None,
                sanitize_text(payload.guest_name, 120),
                payload.guest_email.strip().lower(),
                sanitize_text(payload.guest_phone, 40),
                sanitize_text(payload.reservation_date, 20),
                sanitize_text(payload.reservation_time, 10),
                payload.party_size,
                sanitize_text(payload.seating_area, 80),
                sanitize_text(payload.special_requests, 400),
            ),
        )
        conn.commit()
        return {
            "reservation": {
                "id": cur.lastrowid,
                "confirmation_code": code,
                "reservation_date": payload.reservation_date,
                "reservation_time": payload.reservation_time,
                "party_size": payload.party_size,
                "seating_area": payload.seating_area,
                "status": "CONFIRMED",
            }
        }
    finally:
        conn.close()


@app.get("/api/reviews")
def list_reviews():
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM reviews ORDER BY id DESC LIMIT 30").fetchall()
        return {"reviews": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.post("/api/reviews", status_code=201)
def create_review(payload: ReviewIn):
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO reviews (product_id, author_name, rating, comment) VALUES (?, ?, ?, ?)",
            (payload.product_id, sanitize_text(payload.author_name, 80), payload.rating, sanitize_text(payload.comment, 800)),
        )
        conn.commit()
        return {"review_id": cur.lastrowid, "status": "published"}
    finally:
        conn.close()


@app.post("/api/newsletter", status_code=201)
def subscribe_newsletter(payload: NewsletterIn):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    conn = get_connection()
    try:
        conn.execute("INSERT OR IGNORE INTO newsletter_subscribers (email) VALUES (?)", (email,))
        conn.commit()
        return {"status": "subscribed", "email": email}
    finally:
        conn.close()


@app.post("/api/contact", status_code=201)
def submit_contact(payload: ContactIn):
    if "@" not in payload.email:
        raise HTTPException(status_code=422, detail="Please enter a valid email address.")
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO contact_messages (name, email, subject, message) VALUES (?, ?, ?, ?)",
            (sanitize_text(payload.name, 100), payload.email.strip().lower(), sanitize_text(payload.subject, 160), sanitize_text(payload.message, 2000)),
        )
        conn.commit()
        return {"message_id": cur.lastrowid, "status": "received"}
    finally:
        conn.close()


# ---------------- Admin Dashboard APIs (RBAC Protected) ----------------

@app.get("/api/admin/dashboard")
def admin_dashboard(request: Request):
    require_admin(request, "noire_session")
    conn = get_connection()
    try:
        total_revenue = conn.execute("SELECT COALESCE(SUM(total_amount), 0) FROM orders WHERE status != 'CANCELLED'").fetchone()[0]
        total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        total_customers = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'CUSTOMER'").fetchone()[0]
        total_reservations = conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
        low_stock = conn.execute("SELECT id, name, stock FROM products WHERE stock <= 25 AND is_active = 1").fetchall()
        top_products = conn.execute(
            """SELECT product_name, SUM(quantity) AS units, SUM(line_total) AS revenue
               FROM order_items GROUP BY product_name ORDER BY units DESC LIMIT 5"""
        ).fetchall()
        recent_orders = conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 15").fetchall()
        reservations = conn.execute("SELECT * FROM reservations ORDER BY id DESC LIMIT 15").fetchall()
        users = conn.execute("SELECT id, full_name, email, role, created_at FROM users ORDER BY id DESC").fetchall()
        return {
            "kpis": {
                "total_revenue": round(float(total_revenue), 2),
                "total_orders": total_orders,
                "total_customers": total_customers,
                "total_reservations": total_reservations,
            },
            "low_stock_alerts": [dict(r) for r in low_stock],
            "best_sellers": [dict(r) for r in top_products],
            "recent_orders": [dict(r) for r in recent_orders],
            "reservations": [dict(r) for r in reservations],
            "users": [dict(r) for r in users],
        }
    finally:
        conn.close()


@app.post("/api/admin/products", status_code=201)
def admin_create_product(payload: AdminProductIn, request: Request):
    admin = require_admin(request, "noire_session")
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO products (category_id, name, slug, description, tasting_notes, origin, roast_level, base_price, image_url, badge, is_beverage, stock)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload.category_id,
                sanitize_text(payload.name, 120),
                sanitize_text(payload.slug, 120).lower(),
                sanitize_text(payload.description, 1000),
                sanitize_text(payload.tasting_notes, 200),
                sanitize_text(payload.origin, 120),
                payload.roast_level,
                payload.base_price,
                payload.image_url,
                sanitize_text(payload.badge, 40),
                payload.is_beverage,
                payload.stock,
            ),
        )
        conn.execute(
            "INSERT INTO audit_logs (actor_email, action, entity, details) VALUES (?, 'CREATE', 'PRODUCT', ?)",
            (admin["email"], payload.name),
        )
        conn.commit()
        return {"product_id": cur.lastrowid, "status": "created"}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        conn.close()


@app.patch("/api/admin/orders/{order_id}")
def admin_update_order(order_id: int, payload: AdminOrderStatusIn, request: Request):
    admin = require_admin(request, "noire_session")
    conn = get_connection()
    try:
        existing = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Order not found.")
        tracking = payload.tracking_code if payload.tracking_code is not None else existing["tracking_code"]
        conn.execute("UPDATE orders SET status = ?, tracking_code = ? WHERE id = ?", (payload.status, sanitize_text(tracking, 60), order_id))
        conn.execute(
            "INSERT INTO audit_logs (actor_email, action, entity, details) VALUES (?, 'UPDATE_STATUS', 'ORDER', ?)",
            (admin["email"], f"Order #{order_id} -> {payload.status}"),
        )
        conn.commit()
        return {"status": "updated", "order_id": order_id, "new_status": payload.status}
    finally:
        conn.close()


@app.delete("/api/admin/products/{product_id}")
def admin_delete_product(product_id: int, request: Request):
    admin = require_admin(request, "noire_session")
    conn = get_connection()
    try:
        conn.execute("UPDATE products SET is_active = 0 WHERE id = ?", (product_id,))
        conn.execute(
            "INSERT INTO audit_logs (actor_email, action, entity, details) VALUES (?, 'ARCHIVE', 'PRODUCT', ?)",
            (admin["email"], f"Product #{product_id}"),
        )
        conn.commit()
        return {"status": "archived", "product_id": product_id}
    finally:
        conn.close()


# ---------------- SEO & Frontend Routes ----------------

@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return "User-agent: *\nAllow: /\nDisallow: /api/admin/\nSitemap: http://localhost:3001/sitemap.xml\n"


@app.get("/sitemap.xml", response_class=Response)
def sitemap():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>http://localhost:3001/</loc></url>
  <url><loc>http://localhost:3001/#menu</loc></url>
  <url><loc>http://localhost:3001/#story</loc></url>
  <url><loc>http://localhost:3001/#gallery</loc></url>
  <url><loc>http://localhost:3001/#reservation</loc></url>
  <url><loc>http://localhost:3001/#locations</loc></url>
</urlset>"""
    return Response(content=xml, media_type="application/xml")


@app.get("/i18n_boost.css")
def serve_i18n_css():
    return FileResponse(str(BASE_DIR / "frontend" / "i18n_boost.css"), media_type="text/css")


@app.get("/i18n_boost.js")
def serve_i18n_js():
    return FileResponse(str(BASE_DIR / "frontend" / "i18n_boost.js"), media_type="application/javascript")


@app.get("/health")
def health():
    return {"status": "ok", "service": "noire-coffee", "port": 3001}


@app.get("/", response_class=HTMLResponse)
def serve_home():
    return FileResponse(str(BASE_DIR / "frontend" / "index.html"))

def _s7_coffee_price_lookup(conn, product_id, variant_id):
    row = conn.execute("SELECT name, base_price, stock FROM products WHERE id=? AND is_active=1", (product_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Product {product_id} not found.")
    return row["name"], float(row["base_price"]), int(row["stock"])

import sys as _s7_sys
for _s7_shared_cand in (Path(__file__).resolve().parents[1] / "shared", Path(__file__).resolve().parents[2] / "shared"):
    if _s7_shared_cand.exists() and str(_s7_shared_cand) not in _s7_sys.path:
        _s7_sys.path.insert(0, str(_s7_shared_cand))
from utilities.global_commerce_routes import create_global_commerce_router as _create_gc_router
app.include_router(_create_gc_router("coffee", get_connection, require_admin, _s7_coffee_price_lookup))
