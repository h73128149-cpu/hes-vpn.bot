# -*- coding: utf-8 -*-
"""Standalone HESVPN storefront API. No Telegram bot or bot token required."""
import json, os, re, sqlite3, logging
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = int(os.getenv("PORT", "10000"))
DB_PATH = os.getenv("STORE_DB_PATH", "storefront.db")
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()
CARD_NUMBER = os.getenv("CARD_NUMBER", "").strip()
CARD_HOLDER = os.getenv("CARD_HOLDER", "مدیر فروشگاه").strip()
ORIGIN = os.getenv("MINI_APP_ORIGIN", "*").strip()
PLANS = {
    50000: {"name": "۱۰ گیگ (۱ ماهه)", "volume": "۱۰ گیگابایت", "days": 30},
    100000: {"name": "۲۰ گیگ (۱ ماهه)", "volume": "۲۰ گیگابایت", "days": 30},
    250000: {"name": "۳۰ گیگ (۱ ماهه)", "volume": "۳۰ گیگابایت", "days": 30},
    350000: {"name": "نامحدود (۱ ماهه)", "volume": "نامحدود", "days": 30},
}
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger("hesvpn-store-api")

def connect():
    c = sqlite3.connect(DB_PATH, timeout=20); c.row_factory = sqlite3.Row
    return c

@contextmanager
def db():
    c = connect()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT NOT NULL,
            telegram TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL, plan TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, phone TEXT NOT NULL,
            subject TEXT NOT NULL, message TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL)""")

def now(): return datetime.now().astimezone().isoformat(timespec="seconds")

class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.send_header("Access-Control-Allow-Origin", ORIGIN)
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS"); self.end_headers(); self.wfile.write(body)
    def do_OPTIONS(self): self.send_json(200, {"ok": True})
    def read_body(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size < 1 or size > 16000: raise ValueError("اندازه درخواست نامعتبر است.")
        return json.loads(self.rfile.read(size).decode("utf-8"))
    def admin(self):
        if not ADMIN_API_KEY or self.headers.get("Authorization", "") != "Bearer " + ADMIN_API_KEY:
            self.send_json(401, {"ok": False, "error": "دسترسی غیرمجاز"}); return False
        return True
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/health"):
            return self.send_json(200, {"ok": True, "service": "HESVPN standalone store API"})
        if path == "/api/plans":
            return self.send_json(200, {"plans": [{"price": k, **v} for k, v in PLANS.items()],
                "payment": {"card_number": CARD_NUMBER, "card_holder": CARD_HOLDER}})
        if path == "/api/admin/orders":
            if not self.admin(): return
            with db() as c: rows = [dict(r) for r in c.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 100")]
            return self.send_json(200, {"orders": rows})
        if path == "/api/admin/tickets":
            if not self.admin(): return
            with db() as c: rows = [dict(r) for r in c.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT 100")]
            return self.send_json(200, {"tickets": rows})
        self.send_json(404, {"ok": False, "error": "یافت نشد"})
    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/orders", "/api/tickets"):
            return self.send_json(404, {"ok": False, "error": "یافت نشد"})
        try:
            d = self.read_body(); name = str(d.get("name", "")).strip()[:80]; phone = str(d.get("phone", "")).strip()[:24]
            if len(name) < 2 or len(phone) < 8: return self.send_json(400, {"ok": False, "error": "نام و شماره تماس معتبر وارد کنید."})
            with db() as c:
                if path == "/api/orders":
                    price = int(d.get("price", 0))
                    if price not in PLANS: return self.send_json(400, {"ok": False, "error": "پلن انتخاب‌شده معتبر نیست."})
                    cur = c.execute("INSERT INTO orders(name,phone,telegram,price,plan,note,created_at) VALUES(?,?,?,?,?,?,?)",
                        (name, phone, str(d.get("telegram", "")).strip().lstrip("@")[:64], price, PLANS[price]["name"], str(d.get("note", "")).strip()[:500], now()))
                    return self.send_json(201, {"ok": True, "order_id": cur.lastrowid, "message": "سفارش ثبت شد."})
                message = str(d.get("message", "")).strip()[:3000]
                if len(message) < 5: return self.send_json(400, {"ok": False, "error": "متن پیام باید حداقل ۵ کاراکتر باشد."})
                cur = c.execute("INSERT INTO tickets(name,phone,subject,message,created_at) VALUES(?,?,?,?,?)",
                    (name, phone, str(d.get("subject", "پشتیبانی فروشگاه")).strip()[:100], message, now()))
                return self.send_json(201, {"ok": True, "ticket_id": cur.lastrowid, "message": "درخواست پشتیبانی ثبت شد."})
        except (ValueError, TypeError, json.JSONDecodeError) as e: self.send_json(400, {"ok": False, "error": str(e) or "اطلاعات نامعتبر است."})
        except Exception: log.exception("POST failed"); self.send_json(500, {"ok": False, "error": "خطای داخلی سرور"})
    def do_PATCH(self):
        path = urlparse(self.path).path
        if not self.admin(): return
        match = re.fullmatch(r"/api/admin/(orders|tickets)/(\d+)", path)
        if not match: return self.send_json(404, {"ok": False, "error": "یافت نشد"})
        table, row_id = match.group(1), int(match.group(2))
        try:
            status = str(self.read_body().get("status", ""))
            allowed = {"orders": {"pending", "contacted", "paid", "completed", "cancelled"}, "tickets": {"open", "answered", "closed"}}
            if status not in allowed[table]: return self.send_json(400, {"ok": False, "error": "وضعیت نامعتبر است."})
            with db() as c: cur = c.execute(f"UPDATE {table} SET status=? WHERE id=?", (status, row_id))
            self.send_json(200 if cur.rowcount else 404, {"ok": bool(cur.rowcount), "error": None if cur.rowcount else "مورد پیدا نشد"})
        except Exception: log.exception("PATCH failed"); self.send_json(400, {"ok": False, "error": "درخواست نامعتبر است."})
    def log_message(self, fmt, *args): log.info(fmt, *args)

if __name__ == "__main__":
    if not ADMIN_API_KEY: raise RuntimeError("ADMIN_API_KEY must be configured")
    init_db(); log.info("Standalone store API listening on %s", PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
