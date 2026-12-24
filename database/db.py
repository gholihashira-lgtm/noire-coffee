"""
NOIRÉ COFFEE — Relational SQLite Database (WAL mode, strict Foreign Keys, ACID Transactions, Indexes)
PostgreSQL-compatible schema also mirrored in database/schema.prisma.
"""

import os
import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.utilities.core_security import hash_password

DEFAULT_DB_PATH = str(Path(__file__).resolve().parent / "noire_coffee.db")


def get_db_path() -> str:
    return os.environ.get("COFFEE_DB_PATH", DEFAULT_DB_PATH)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'CUSTOMER' CHECK(role IN ('CUSTOMER', 'STAFF', 'ADMIN')),
    phone TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    description TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    tasting_notes TEXT DEFAULT '',
    origin TEXT DEFAULT '',
    roast_level INTEGER DEFAULT 3 CHECK(roast_level BETWEEN 1 AND 5),
    base_price REAL NOT NULL CHECK(base_price >= 0),
    image_url TEXT NOT NULL,
    badge TEXT DEFAULT '',
    is_beverage INTEGER NOT NULL DEFAULT 1,
    stock INTEGER NOT NULL DEFAULT 100 CHECK(stock >= 0),
    is_active INTEGER NOT NULL DEFAULT 1,
    sku TEXT DEFAULT '',
    name_fa TEXT DEFAULT '',
    description_fa TEXT DEFAULT '',
    mobile_image_url TEXT DEFAULT '',
    is_demo INTEGER DEFAULT 1,
    status TEXT DEFAULT 'PUBLISHED',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS coupons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    discount_percent REAL NOT NULL CHECK(discount_percent > 0 AND discount_percent <= 80),
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_number TEXT NOT NULL UNIQUE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    customer_phone TEXT DEFAULT '',
    fulfillment_type TEXT NOT NULL CHECK(fulfillment_type IN ('DINE_IN', 'TAKEAWAY', 'DELIVERY')),
    delivery_address TEXT DEFAULT '',
    table_number TEXT DEFAULT '',
    subtotal REAL NOT NULL,
    discount_amount REAL NOT NULL DEFAULT 0,
    delivery_fee REAL NOT NULL DEFAULT 0,
    total_amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'CONFIRMED' CHECK(status IN ('PENDING', 'CONFIRMED', 'PREPARING', 'READY', 'COMPLETED', 'CANCELLED')),
    payment_status TEXT NOT NULL DEFAULT 'PAID_TEST' CHECK(payment_status IN ('PENDING', 'PAID_TEST', 'REFUNDED')),
    tracking_code TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
    product_name TEXT NOT NULL,
    size TEXT DEFAULT 'Regular',
    milk TEXT DEFAULT 'None',
    addons_json TEXT DEFAULT '[]',
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    unit_price REAL NOT NULL,
    line_total REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    confirmation_code TEXT NOT NULL UNIQUE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    guest_name TEXT NOT NULL,
    guest_email TEXT NOT NULL,
    guest_phone TEXT DEFAULT '',
    reservation_date TEXT NOT NULL,
    reservation_time TEXT NOT NULL,
    party_size INTEGER NOT NULL CHECK(party_size BETWEEN 1 AND 12),
    seating_area TEXT NOT NULL DEFAULT 'Main Lounge',
    special_requests TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'CONFIRMED' CHECK(status IN ('CONFIRMED', 'SEATED', 'COMPLETED', 'CANCELLED')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER REFERENCES products(id) ON DELETE CASCADE,
    author_name TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS newsletter_subscribers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    subscribed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS contact_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    subject TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_email TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    details TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_coffee_products_cat ON products(category_id);
CREATE INDEX IF NOT EXISTS idx_coffee_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_coffee_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_coffee_reservations_date ON reservations(reservation_date);
"""


def init_db() -> None:
    conn = get_connection()
    try:
        conn.executescript(SCHEMA_SQL)
        # Seed Admin & Demo Customer if absent
        if not conn.execute("SELECT 1 FROM users WHERE email = ?", ("admin@noirecoffee.com",)).fetchone():
            conn.execute(
                "INSERT INTO users (full_name, email, password_hash, role, phone) VALUES (?, ?, ?, ?, ?)",
                ("Elena Vance (Admin)", "admin@noirecoffee.com", hash_password("NoireAdmin!2026"), "ADMIN", "+1-212-555-0101"),
            )
        if not conn.execute("SELECT 1 FROM users WHERE email = ?", ("guest@noirecoffee.com",)).fetchone():
            conn.execute(
                "INSERT INTO users (full_name, email, password_hash, role, phone) VALUES (?, ?, ?, ?, ?)",
                ("Julian Mercer", "guest@noirecoffee.com", hash_password("NoireGuest!2026"), "CUSTOMER", "+1-212-555-0199"),
            )

        # Seed Categories
        cats = [
            ("Espresso Bar", "espresso-bar", "Precision-extracted single-origin and signature espresso drinks."),
            ("Cold & Signature", "cold-signature", "Slow-steeped cold brews, ceremonial matcha, and house signatures."),
            ("Artisanal Patisserie", "patisserie", "Laminated French pastries and small-batch luxury desserts."),
            ("Reserve Beans", "reserve-beans", "Whole-bean micro-lots roasted weekly in small batches."),
        ]
        for name, slug, desc in cats:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, slug, description) VALUES (?, ?, ?)",
                (name, slug, desc),
            )

        cat_map = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM categories").fetchall()}

        # Seed all 10 required products + 2 Reserve items (12 total, 12 distinct WebP images)
        products = [
            ("espresso-bar", "Espresso", "espresso", "Double ristretto pulled from our washed Ethiopian Yirgacheffe & Colombian Huila house blend with velvety hazelnut crema.", "Dark Cocoa · Bergamot · Roasted Hazelnut", "Ethiopia / Colombia", 4, 4.50, "/images/coffee_01.webp", "MOST POPULAR", 1, 120),
            ("espresso-bar", "Cappuccino", "cappuccino", "Balanced 6oz espresso crowned with dense, micro-foamed organic pasture-raised milk and cocoa dusting.", "Toasted Almond · Caramel · Velvety Cream", "Colombia Huila", 3, 5.75, "/images/coffee_02.webp", "MOST POPULAR", 1, 110),
            ("espresso-bar", "Latte", "latte", "Silky steamed milk poured through a double shot of NOIRÉ Signature Espresso, finished with bespoke rosetta art.", "Sweet Cream · Milk Chocolate · Brown Sugar", "Brazil / Ethiopia", 3, 6.25, "/images/coffee_03.webp", "", 1, 130),
            ("espresso-bar", "Flat White", "flat-white", "Double ristretto folded into whisper-thin velvety microfoam for a bold, espresso-forward Australian classic.", "Molasses · Dark Fig · Crisp Cocoa", "Guatemala Antigua", 4, 5.95, "/images/coffee_04.webp", "NEW", 1, 95),
            ("cold-signature", "Cold Brew", "cold-brew", "18-hour cold-steeped single-origin Colombian concentrate served over crystal hand-cut ice.", "Black Cherry · Cacao Nib · Smooth Finish", "Colombia Cauca", 3, 6.00, "/images/coffee_05.webp", "MOST POPULAR", 1, 80),
            ("espresso-bar", "Mocha", "mocha", "70% Valrhona dark chocolate ganache melted directly into fresh espresso with steamed milk.", "Valrhona Dark Chocolate · Espresso · Vanilla", "Ecuador / Colombia", 4, 6.75, "/images/coffee_06.webp", "", 1, 85),
            ("cold-signature", "Matcha", "matcha", "First-harvest ceremonial Uji matcha whisked to order with bamboo chasen and velvety oat or dairy milk.", "Sweet Umami · Fresh Grass · White Chocolate", "Uji, Kyoto, Japan", 1, 6.95, "/images/coffee_07.webp", "NEW", 1, 70),
            ("patisserie", "Croissant", "croissant", "72-hour cold-fermented French pastry laminated with Normandy AOP cultured butter, baked golden every morning.", "Cultured Butter · Honeyed Crust · Flaky Layers", "House Viennoiserie", 2, 5.50, "/images/coffee_08.webp", "MOST POPULAR", 0, 45),
            ("patisserie", "Cheesecake", "cheesecake", "Caramelized San Sebastián burnt Basque cheesecake with a custardy Madagascar vanilla center.", "Caramelized Sugar · Madagascar Vanilla · Cultured Cream", "House Patisserie", 2, 8.75, "/images/coffee_09.webp", "NEW", 0, 30),
            ("patisserie", "Tiramisu", "tiramisu", "Savoiardi biscuits steeped in NOIRÉ espresso and Marsala, layered with whipped mascarpone and bitter cocoa.", "Espresso Soak · Mascarpone · Valrhona Cocoa", "House Patisserie", 3, 9.25, "/images/coffee_10.webp", "MOST POPULAR", 0, 28),
            ("reserve-beans", "Noiré Reserve Gesha (250g)", "noire-reserve-gesha", "Washed Panama Boquete Gesha micro-lot roasted light for pour-over clarity and floral perfume.", "Jasmine Blossom · White Peach · Honey", "Boquete, Panama", 2, 34.00, "/images/coffee_11.webp", "RESERVE", 0, 20),
            ("reserve-beans", "Architectural House Blend (250g)", "architectural-house-blend", "Our flagship espresso blend engineered for chocolatey sweetness and syrupy crema at home.", "Roasted Hazelnut · Praline · Plum", "Ethiopia & Brazil", 4, 21.00, "/images/coffee_12.webp", "", 0, 60),
        ]
        for cat_slug, name, slug, desc, notes, origin, roast, price, img, badge, is_bev, stock in products:
            conn.execute(
                """INSERT OR IGNORE INTO products
                (category_id, name, slug, description, tasting_notes, origin, roast_level, base_price, image_url, badge, is_beverage, stock)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (cat_map[cat_slug], name, slug, desc, notes, origin, roast, price, img, badge, is_bev, stock),
            )

        # Seed Coupons
        conn.execute("INSERT OR IGNORE INTO coupons (code, discount_percent) VALUES ('NOIRE10', 10.0)")
        conn.execute("INSERT OR IGNORE INTO coupons (code, discount_percent) VALUES ('ESPRESSO15', 15.0)")

        # Seed Reviews
        if conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0:
            reviews = [
                (1, "Claire Beaumont", 5, "The cleanest double ristretto in SoHo. The travertine bar and warm copper lighting make every morning ritual feel calm.", "2026-12-18"),
                (2, "Marcus Sterling", 5, "Silky microfoam on the Flat White and the Normandy butter croissant rivals Paris. Online ordering pickup was ready on the minute.", "2026-12-20"),
                (7, "Hana Sato", 5, "Genuine ceremonial Uji matcha—zero bitterness, vibrant color, and balanced oat milk texture.", "2026-12-22"),
                (10, "Daniel Alvarez", 4, "The Basque cheesecake and Tiramisu pair effortlessly with the Cold Brew. Highly recommend reserving a lounge table on weekends.", "2026-12-23"),
            ]
            for pid, author, rating, comment, dt in reviews:
                conn.execute(
                    "INSERT INTO reviews (product_id, author_name, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)",
                    (pid, author, rating, comment, dt),
                )

        # Seed 1 Sample Order & 1 Sample Reservation for Admin Analytics
        if conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0:
            conn.execute(
                """INSERT INTO orders (order_number, user_id, customer_name, customer_email, fulfillment_type, subtotal, total_amount, status, tracking_code)
                VALUES ('NC-2026-1001', 2, 'Julian Mercer', 'guest@noirecoffee.com', 'TAKEAWAY', 18.25, 18.25, 'COMPLETED', 'PICKUP-A12')"""
            )
            conn.execute(
                """INSERT INTO order_items (order_id, product_id, product_name, size, milk, addons_json, quantity, unit_price, line_total)
                VALUES (1, 1, 'Espresso', 'Regular', 'None', '[]', 2, 4.50, 9.00),
                       (1, 10, 'Tiramisu', 'Regular', 'None', '[]', 1, 9.25, 9.25)"""
            )
        if conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0] == 0:
            conn.execute(
                """INSERT INTO reservations (confirmation_code, user_id, guest_name, guest_email, reservation_date, reservation_time, party_size, seating_area, status)
                VALUES ('RES-9041', 2, 'Julian Mercer', 'guest@noirecoffee.com', '2026-12-26', '10:30', 2, 'Copper Tasting Bar', 'CONFIRMED')"""
            )
        conn.commit()
    finally:
        conn.close()
