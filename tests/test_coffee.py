"""
NOIRÉ COFFEE — Comprehensive Automated Test Suite (22 Functional, Edge-Case & Security Scenarios)
Executed live against FastAPI + SQLite WAL database via TestClient.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BASE_DIR.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(BASE_DIR))

# Use isolated temp DB for clean repeatable tests
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["COFFEE_DB_PATH"] = _tmp_db.name

from fastapi.testclient import TestClient
from backend.main import app


class TestNoireCoffeeSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_01_health_endpoint(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["service"], "noire-coffee")

    def test_02_homepage_renders_seo_and_brand(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("NOIRÉ", r.text)
        self.assertIn("application/ld+json", r.text)

    def test_03_robots_and_sitemap(self):
        self.assertEqual(self.client.get("/robots.txt").status_code, 200)
        sm = self.client.get("/sitemap.xml")
        self.assertEqual(sm.status_code, 200)
        self.assertIn("<urlset", sm.text)

    def test_04_list_all_seeded_products_includes_10_required(self):
        r = self.client.get("/api/products")
        self.assertEqual(r.status_code, 200)
        names = {p["name"] for p in r.json()["products"]}
        for required in ["Espresso", "Cappuccino", "Latte", "Flat White", "Cold Brew", "Mocha", "Matcha", "Croissant", "Cheesecake", "Tiramisu"]:
            self.assertIn(required, names)

    def test_05_filter_by_category(self):
        r = self.client.get("/api/products?category=patisserie")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(all(p["category_slug"] == "patisserie" for p in r.json()["products"]))

    def test_06_search_products(self):
        r = self.client.get("/api/products?q=Matcha")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["products"]), 1)

    def test_07_product_detail_by_slug_and_404(self):
        self.assertEqual(self.client.get("/api/products/espresso").status_code, 200)
        self.assertEqual(self.client.get("/api/products/nonexistent-drink").status_code, 404)

    def test_08_register_and_duplicate_email_blocked(self):
        payload = {"full_name": "Sara Lin", "email": "sara.lin@example.com", "password": "StrongPassword!1"}
        r1 = self.client.post("/api/auth/register", json=payload)
        self.assertEqual(r1.status_code, 201)
        r2 = self.client.post("/api/auth/register", json=payload)
        self.assertEqual(r2.status_code, 409)

    def test_09_login_invalid_credentials_rejected(self):
        r = self.client.post("/api/auth/login", json={"email": "admin@noirecoffee.com", "password": "WrongPassword"})
        self.assertEqual(r.status_code, 401)

    def test_10_order_with_customization_and_coupon(self):
        r = self.client.post("/api/orders", json={
            "customer_name": "Sara Lin",
            "customer_email": "sara.lin@example.com",
            "fulfillment_type": "TAKEAWAY",
            "coupon_code": "NOIRE10",
            "items": [{"product_id": 1, "quantity": 2, "size": "Grande", "milk": "Oat", "addons": ["Extra Shot"]}],
        })
        self.assertEqual(r.status_code, 201)
        order = r.json()["order"]
        # Espresso $4.50 + Grande $1.50 + Oat $0.85 + Extra Shot $1.50 = $8.35 * 2 = $16.70; 10% off = $1.67 => $15.03
        self.assertAlmostEqual(order["subtotal"], 16.70, places=2)
        self.assertAlmostEqual(order["discount_amount"], 1.67, places=2)
        self.assertAlmostEqual(order["total_amount"], 15.03, places=2)
        # Track order immediately
        tr = self.client.get(f"/api/orders/track/{order['order_number']}")
        self.assertEqual(tr.status_code, 200)

    def test_11_delivery_order_requires_address(self):
        r = self.client.post("/api/orders", json={
            "customer_name": "Test User",
            "customer_email": "test@example.com",
            "fulfillment_type": "DELIVERY",
            "delivery_address": "",
            "items": [{"product_id": 1, "quantity": 1}],
        })
        self.assertEqual(r.status_code, 422)

    def test_12_order_exceeding_stock_rejected(self):
        r = self.client.post("/api/orders", json={
            "customer_name": "Bulk Buyer",
            "customer_email": "bulk@example.com",
            "fulfillment_type": "TAKEAWAY",
            "items": [{"product_id": 11, "quantity": 50}],  # Reserve Gesha has stock 20
        })
        self.assertEqual(r.status_code, 409)

    def test_13_invalid_coupon_rejected(self):
        r = self.client.post("/api/orders", json={
            "customer_name": "Coupon Tester",
            "customer_email": "c@example.com",
            "fulfillment_type": "DINE_IN",
            "coupon_code": "FAKE99",
            "items": [{"product_id": 1, "quantity": 1}],
        })
        self.assertEqual(r.status_code, 422)

    def test_14_table_reservation_creation(self):
        r = self.client.post("/api/reservations", json={
            "guest_name": "Aria Vance",
            "guest_email": "aria@example.com",
            "reservation_date": "2026-12-28",
            "reservation_time": "10:30",
            "party_size": 4,
            "seating_area": "Copper Tasting Bar",
        })
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["reservation"]["confirmation_code"].startswith("RES-"))

    def test_15_reservation_invalid_party_size_rejected(self):
        r = self.client.post("/api/reservations", json={
            "guest_name": "Huge Party",
            "guest_email": "huge@example.com",
            "reservation_date": "2026-12-28",
            "reservation_time": "10:30",
            "party_size": 50,
        })
        self.assertEqual(r.status_code, 422)

    def test_16_review_submission_and_xss_sanitization(self):
        r = self.client.post("/api/reviews", json={
            "product_id": 1,
            "author_name": "<script>alert(1)</script>",
            "rating": 5,
            "comment": "Wonderful espresso crema and warm hospitality!",
        })
        self.assertEqual(r.status_code, 201)
        revs = self.client.get("/api/reviews").json()["reviews"]
        self.assertTrue(any("&lt;script&gt;" in rev["author_name"] for rev in revs))

    def test_17_newsletter_and_contact_forms(self):
        self.assertEqual(self.client.post("/api/newsletter", json={"email": "vip@example.com"}).status_code, 201)
        self.assertEqual(self.client.post("/api/contact", json={
            "name": "Leo", "email": "leo@example.com", "subject": "Private Event", "message": "Interested in booking the lounge."
        }).status_code, 201)

    def test_18_admin_route_blocks_unauthenticated_and_customer(self):
        c_unauth = TestClient(app)
        self.assertEqual(c_unauth.get("/api/admin/dashboard").status_code, 401)
        c_unauth.post("/api/auth/login", json={"email": "guest@noirecoffee.com", "password": "NoireGuest!2026"})
        self.assertEqual(c_unauth.get("/api/admin/dashboard").status_code, 403)

    def test_19_admin_login_dashboard_and_order_status_update(self):
        c_admin = TestClient(app)
        login_res = c_admin.post("/api/auth/login", json={"email": "admin@noirecoffee.com", "password": "NoireAdmin!2026"})
        self.assertEqual(login_res.status_code, 200)
        dash = c_admin.get("/api/admin/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertGreater(dash.json()["kpis"]["total_revenue"], 0)
        upd = c_admin.patch("/api/admin/orders/1", json={"status": "READY", "tracking_code": "BAR-01"})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["new_status"], "READY")

    def test_20_admin_create_and_archive_product(self):
        c_admin = TestClient(app)
        c_admin.post("/api/auth/login", json={"email": "admin@noirecoffee.com", "password": "NoireAdmin!2026"})
        cr = c_admin.post("/api/admin/products", json={
            "category_id": 1, "name": "Cortado Noir", "slug": "cortado-noir",
            "description": "Equal parts double espresso and warm textured milk.",
            "base_price": 5.25, "stock": 40
        })
        self.assertEqual(cr.status_code, 201)
        pid = cr.json()["product_id"]
        ar = c_admin.delete(f"/api/admin/products/{pid}")
        self.assertEqual(ar.status_code, 200)

    def test_21_empty_order_items_rejected(self):
        r = self.client.post("/api/orders", json={
            "customer_name": "Empty", "customer_email": "e@example.com", "fulfillment_type": "TAKEAWAY", "items": []
        })
        self.assertEqual(r.status_code, 422)

    def test_22_static_webp_images_served(self):
        r = self.client.get("/images/coffee_01.webp")
        self.assertEqual(r.status_code, 200)
        self.assertIn("image/webp", r.headers.get("content-type", ""))



    def test_23_session2_gallery_and_modals(self):
        html = self.client.get("/").text
        self.assertIn("ordersModal", html)
        self.assertIn("ncMobileBar", html)
        self.assertIn("coffee_18.webp", html)

    def test_24_responsive_css_and_reduced_motion(self):
        css = self.client.get("/static/styles.css").text
        self.assertIn("@media (max-width: 768px)", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn(".nc-mobile-bar", css)

    def test_25_expanded_webp_library_served(self):
        for name in ("coffee_18.webp", "coffee_40.webp", "coffee_40_mobile.webp", "coffee_40_thumb.webp"):
            r = self.client.get(f"/images/{name}")
            self.assertEqual(r.status_code, 200, f"Missing {name}")

    def test_26_unknown_order_tracking_404(self):
        r = self.client.get("/api/orders/track/NC-NONEXISTENT-999")
        self.assertEqual(r.status_code, 404)

    def test_27_invalid_email_rejected_on_register(self):
        r = self.client.post("/api/auth/register", json={
            "full_name": "Bad Email", "email": "not-an-email", "password": "ValidPassword!9"
        })
        self.assertIn(r.status_code, (400, 422))


    def test_28_security_headers_present(self):
        r = self.client.get("/health")
        self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(r.headers.get("x-frame-options"), "DENY")
        self.assertEqual(r.headers.get("referrer-policy"), "strict-origin-when-cross-origin")

    def test_29_full_54_source_webp_library_served(self):
        for name in ("coffee_54.webp", "coffee_54_mobile.webp", "coffee_54_thumb.webp"):
            r = self.client.get(f"/images/{name}")
            self.assertEqual(r.status_code, 200, f"Missing {name}")

    def test_30_sqli_search_payload_safe(self):
        r = self.client.get("/api/products?q=' OR 1=1 --")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json().get("products"), list)

    def test_31_logout_clears_session(self):
        c = TestClient(app)
        c.post("/api/auth/login", json={"email": "guest@noirecoffee.com", "password": "NoireGuest!2026"})
        self.assertEqual(c.get("/api/auth/me").status_code, 200)
        c.post("/api/auth/logout")
        self.assertEqual(c.get("/api/auth/me").status_code, 401)

    def test_32_seo_meta_and_structured_data(self):
        html = self.client.get("/").text
        self.assertIn('name="description"', html)
        self.assertIn('application/ld+json', html)

    def test_33_negative_quantity_rejected(self):
        r = self.client.post("/api/orders", json={
            "customer_name": "Neg", "customer_email": "n@example.com", "fulfillment_type": "TAKEAWAY",
            "items": [{"product_id": 1, "quantity": -2}]
        })
        self.assertIn(r.status_code, (400, 422))

    def test_34_categories_non_empty(self):
        r = self.client.get("/api/categories")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.json().get("categories", [])), 3)

    def test_35_research_100_plus_brands_documented(self):
        txt = (Path(__file__).resolve().parents[2] / "research" / "coffee-research.md").read_text(encoding="utf-8")
        self.assertIn("| 102 |", txt)

if __name__ == "__main__":
    unittest.main(verbosity=2)
