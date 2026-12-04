"""Telegram reseller bot for an SMM panel (SMMGen API v2)."""

import json
import logging
import os
import sqlite3
import time
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from smm_client import SmmClient, SmmError

load_dotenv()
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("bot")

BOT_TOKEN = os.environ["BOT_TOKEN"]
SMM_API_KEY = os.environ["SMM_API_KEY"]
SMM_API_URL = os.getenv("SMM_API_URL", "https://smmgen.com/api/v2")
MARKUP = Decimal(os.getenv("MARKUP_PERCENT", "30"))
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
DB_PATH = os.getenv("DB_PATH", "bot.db")
CURRENCY = os.getenv("CURRENCY", "USD")
CATALOG_TTL = 3600  # seconds to keep the panel's service list cached

SERVICES_FILE = Path(__file__).parent / "services.json"
MONEY = Decimal("0.0001")


# ---------- database ----------

def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = db()
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id INTEGER PRIMARY KEY,
                balance TEXT NOT NULL DEFAULT '0'
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id INTEGER NOT NULL,
                service_id INTEGER NOT NULL,
                link TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                cost TEXT NOT NULL,
                panel_order TEXT,
                status TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )
    conn.close()


def get_balance(tg_id: int) -> Decimal:
    conn = db()
    row = conn.execute("SELECT balance FROM users WHERE tg_id = ?", (tg_id,)).fetchone()
    conn.close()
    return Decimal(row["balance"]) if row else Decimal("0")


def change_balance(tg_id: int, delta: Decimal) -> Decimal:
    conn = db()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (tg_id, balance) VALUES (?, '0')", (tg_id,)
        )
        current = Decimal(
            conn.execute(
                "SELECT balance FROM users WHERE tg_id = ?", (tg_id,)
            ).fetchone()["balance"]
        )
        new = current + delta
        conn.execute(
            "UPDATE users SET balance = ? WHERE tg_id = ?", (str(new), tg_id)
        )
    conn.close()
    return new


def save_order(tg_id, service_id, link, quantity, cost, panel_order, status) -> int:
    conn = db()
    with conn:
        cur = conn.execute(
            """INSERT INTO orders
               (tg_id, service_id, link, quantity, cost, panel_order, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (tg_id, service_id, link, quantity, str(cost), panel_order, status, int(time.time())),
        )
        order_id = cur.lastrowid
    conn.close()
    return order_id


def set_order(order_id: int, panel_order, status: str) -> None:
    conn = db()
    with conn:
        conn.execute(
            "UPDATE orders SET panel_order = ?, status = ? WHERE id = ?",
            (panel_order, status, order_id),
        )
    conn.close()


def get_order(order_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    conn.close()
    return row


# ---------- services ----------

def load_services_config() -> list[dict]:
    """services.json: [{"id": 1234, "name": "Instagram followers"}, ...]"""
    if not SERVICES_FILE.exists():
        return []
    return json.loads(SERVICES_FILE.read_text(encoding="utf-8"))


async def refresh_catalog(bot_data: dict) -> None:
    raw = await bot_data["smm"].services()
    catalog = {}
    for item in raw:
        sid = int(item.get("service") or item.get("id"))
        catalog[sid] = {
            "name": str(item.get("name", "")),
            "rate": Decimal(str(item["rate"])),
            "min": int(item["min"]),
            "max": int(item["max"]),
        }
    bot_data["catalog"] = catalog
    bot_data["catalog_at"] = time.time()


async def ensure_catalog(bot_data: dict) -> None:
    if time.time() - bot_data.get("catalog_at", 0) > CATALOG_TTL:
        await refresh_catalog(bot_data)


def sell_price_per_1000(panel_rate: Decimal) -> Decimal:
    return (panel_rate * (1 + MARKUP / 100)).quantize(MONEY, ROUND_HALF_UP)


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


# ---------- handlers ----------

HELP_TEXT = (
    "স্বাগতম!\n\n"
    "/services - সার্ভিস ও দাম দেখুন\n"
    "/order <service_id> <quantity> <link> - অর্ডার দিন\n"
    "/status <order_no> - অর্ডারের অবস্থা দেখুন\n"
    "/balance - আপনার ব্যালেন্স দেখুন"
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT)


async def services(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bd = context.bot_data
    try:
        await ensure_catalog(bd)
    except (httpx.HTTPError, SmmError, KeyError, ValueError):
        log.exception("could not load service list")
        await update.message.reply_text("এখন সার্ভিস তালিকা আনা যাচ্ছে না। পরে আবার চেষ্টা করুন।")
        return

    lines = []
    for svc in bd.get("services_cfg", []):
        info = bd["catalog"].get(int(svc["id"]))
        if not info:
            continue
        price = sell_price_per_1000(info["rate"])
        lines.append(
            f"ID {svc['id']}: {svc['name']}\n"
            f"  {price} {CURRENCY} / 1000 | min {info['min']} - max {info['max']}"
        )
    if not lines:
        await update.message.reply_text("এখন কোনো সার্ভিস পাওয়া যাচ্ছে না।")
        return
    await update.message.reply_text("\n\n".join(lines))


async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await update.message.reply_text(f"আপনার ব্যালেন্স: {get_balance(uid)} {CURRENCY}")


async def order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    args = context.args
    if len(args) != 3:
        await update.message.reply_text(
            "ব্যবহার: /order <service_id> <quantity> <link>\nউদাহরণ: /order 1234 1000 https://..."
        )
        return

    try:
        service_id = int(args[0])
        quantity = int(args[1])
    except ValueError:
        await update.message.reply_text("service_id ও quantity অবশ্যই সংখ্যা হতে হবে।")
        return
    link = args[2]
    if not link.startswith(("https://", "http://")):
        await update.message.reply_text("সঠিক লিংক দিন (https:// দিয়ে শুরু)।")
        return

    bd = context.bot_data
    configured = {int(s["id"]) for s in bd.get("services_cfg", [])}
    if service_id not in configured:
        await update.message.reply_text("এই service_id পাওয়া যায়নি। /services দেখুন।")
        return

    try:
        await ensure_catalog(bd)
    except (httpx.HTTPError, SmmError, KeyError, ValueError):
        log.exception("could not load service list")
        await update.message.reply_text("এখন অর্ডার নেওয়া যাচ্ছে না। পরে আবার চেষ্টা করুন।")
        return

    info = bd["catalog"].get(service_id)
    if not info:
        await update.message.reply_text("এই সার্ভিসটি এখন পাওয়া যাচ্ছে না।")
        return
    if not (info["min"] <= quantity <= info["max"]):
        await update.message.reply_text(
            f"পরিমাণ হতে হবে {info['min']} থেকে {info['max']} এর মধ্যে।"
        )
        return

    price = sell_price_per_1000(info["rate"])
    cost = (price * quantity / 1000).quantize(MONEY, ROUND_HALF_UP)
    if get_balance(uid) < cost:
        await update.message.reply_text(
            f"ব্যালেন্স কম। এই অর্ডারের দাম {cost} {CURRENCY}, আপনার ব্যালেন্স {get_balance(uid)} {CURRENCY}।"
        )
        return

    # Take the money first, so two quick orders cannot both spend the same balance.
    change_balance(uid, -cost)
    local_id = save_order(uid, service_id, link, quantity, cost, None, "sending")

    try:
        result = await bd["smm"].add(service=service_id, link=link, quantity=quantity)
        panel_order = str(result["order"])
    except SmmError as exc:
        # The panel refused the order, so refund.
        change_balance(uid, cost)
        set_order(local_id, None, "rejected")
        await update.message.reply_text(f"অর্ডার ব্যর্থ হয়েছে: {exc}\nটাকা ফেরত দেওয়া হয়েছে।")
        return
    except (httpx.HTTPError, KeyError, ValueError):
        # Unknown outcome: the order may have reached the panel. Do NOT refund
        # automatically or retry, or the customer could be charged twice or
        # receive a double order. An admin checks this one manually.
        log.exception("add order outcome unknown (local id %s)", local_id)
        set_order(local_id, None, "unknown")
        await update.message.reply_text(
            f"অর্ডারের ফলাফল নিশ্চিত করা যাচ্ছে না (অর্ডার নম্বর {local_id})। "
            "এডমিনের সাথে যোগাযোগ করুন।"
        )
        for admin in ADMIN_IDS:
            await context.bot.send_message(
                admin,
                f"CHECK: order {local_id} by {uid} (service {service_id}, qty {quantity}) "
                "outcome unknown. Check the panel before refunding.",
            )
        return

    set_order(local_id, panel_order, "placed")
    await update.message.reply_text(
        f"অর্ডার দেওয়া হয়েছে। অর্ডার নম্বর: {local_id}\n"
        f"দাম: {cost} {CURRENCY} | বাকি ব্যালেন্স: {get_balance(uid)} {CURRENCY}"
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("ব্যবহার: /status <order_no>")
        return
    row = get_order(int(context.args[0]))
    if not row or (row["tg_id"] != uid and not is_admin(uid)):
        await update.message.reply_text("এই অর্ডার খুঁজে পাওয়া যায়নি।")
        return
    if not row["panel_order"]:
        await update.message.reply_text(f"অর্ডার {row['id']}: অবস্থা {row['status']}")
        return
    try:
        info = await context.bot_data["smm"].status(row["panel_order"])
    except (httpx.HTTPError, SmmError, ValueError):
        log.exception("status check failed")
        await update.message.reply_text("এখন অবস্থা দেখা যাচ্ছে না। পরে আবার চেষ্টা করুন।")
        return
    await update.message.reply_text(
        f"অর্ডার {row['id']}\n"
        f"অবস্থা: {info.get('status')}\n"
        f"বাকি: {info.get('remains', '-')}"
    )


# ---------- admin ----------

async def credit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(context.args) != 2:
        await update.message.reply_text("ব্যবহার: /credit <tg_id> <amount>")
        return
    try:
        target = int(context.args[0])
        amount = Decimal(context.args[1])
    except (ValueError, ArithmeticError):
        await update.message.reply_text("tg_id ও amount সঠিক হতে হবে।")
        return
    new = change_balance(target, amount)
    await update.message.reply_text(f"{target} এর নতুন ব্যালেন্স: {new} {CURRENCY}")


async def panel_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    try:
        data = await context.bot_data["smm"].balance()
    except (httpx.HTTPError, SmmError, ValueError):
        log.exception("panel balance failed")
        await update.message.reply_text("প্যানেল ব্যালেন্স আনা যাচ্ছে না।")
        return
    await update.message.reply_text(f"প্যানেল ব্যালেন্স: {data.get('balance')} {data.get('currency')}")


async def catalog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin only: list every service the panel offers, to pick IDs for services.json."""
    if not is_admin(update.effective_user.id):
        return
    try:
        await ensure_catalog(context.bot_data)
    except (httpx.HTTPError, SmmError, KeyError, ValueError):
        log.exception("could not load service list")
        await update.message.reply_text("সার্ভিস তালিকা আনা যাচ্ছে না।")
        return
    lines = [
        f"{sid} | {info['name']} | rate {info['rate']} | min {info['min']} | max {info['max']}"
        for sid, info in sorted(context.bot_data["catalog"].items())
    ]
    chunk, chunks = "", []
    for line in lines:
        if len(chunk) + len(line) + 1 > 3500:
            chunks.append(chunk)
            chunk = ""
        chunk += line + "\n"
    if chunk:
        chunks.append(chunk)
    for text in chunks:
        await update.message.reply_text(text)


# ---------- startup ----------

async def post_init(app: Application):
    init_db()
    app.bot_data["smm"] = SmmClient(SMM_API_URL, SMM_API_KEY)
    app.bot_data["services_cfg"] = load_services_config()
    app.bot_data["catalog"] = {}
    app.bot_data["catalog_at"] = 0.0
    try:
        await refresh_catalog(app.bot_data)
        log.info("loaded %d panel services", len(app.bot_data["catalog"]))
    except Exception:
        log.exception("could not load panel services at startup; will retry on demand")


async def post_shutdown(app: Application):
    await app.bot_data["smm"].close()


def main():
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("services", services))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CommandHandler("order", order))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("credit", credit))
    app.add_handler(CommandHandler("panelbalance", panel_balance))
    app.add_handler(CommandHandler("catalog", catalog))
    app.run_polling()


if __name__ == "__main__":
    main()
