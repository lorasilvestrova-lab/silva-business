"""SILVA test bot. Order information is restricted to explicit Telegram user IDs."""

import hashlib
import hmac
import json
import os
import threading
import urllib.request

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
SHOP_URL = os.getenv("SILVA_SITE_URL", "https://silva-2611-cart-test.umberhaven9.chatgpt.site").strip()
CHANNEL_URL = "https://t.me/silva7km"
WEBHOOK_URL = os.getenv("TELEGRAM_WEBHOOK_URL", "https://silva-business.onrender.com/telegram/webhook").strip()
WEBHOOK_SECRET = hashlib.sha256(("silva-webhook:" + TOKEN).encode()).hexdigest() if TOKEN else ""


def admin_ids():
    values = [os.getenv("TELEGRAM_OWNER_ID", ""), os.getenv("TELEGRAM_GLEB_ID", "")]
    values.extend(os.getenv("TELEGRAM_ADMIN_IDS", "").replace(";", ",").split(","))
    return {int(v.strip()) for v in values if v.strip().isdigit() and int(v.strip()) > 0}


def is_admin(user_id):
    return isinstance(user_id, int) and user_id in admin_ids()


def verify_webhook(header):
    return bool(TOKEN and header and hmac.compare_digest(str(header), WEBHOOK_SECRET))


def api(method, **data):
    if not TOKEN:
        raise RuntimeError("Telegram bot token not configured")
    request = urllib.request.Request(
        "https://api.telegram.org/bot" + TOKEN + "/" + method,
        json.dumps(data, ensure_ascii=False).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.load(response)
        if not result.get("ok"):
            raise RuntimeError("Telegram request was rejected")
        return result.get("result")


def shop_buttons():
    return {"inline_keyboard": [
        [{"text": "🛍 Відкрити SILVA", "web_app": {"url": SHOP_URL}}],
        [{"text": "📣 Telegram-канал SILVA", "url": CHANNEL_URL}],
    ]}


def admin_buttons():
    return {"inline_keyboard": [
        [{"text": "📦 Нові заявки", "callback_data": "orders"},
         {"text": "💳 Оплачені", "callback_data": "paid"}],
        [{"text": "🚚 На відправлення", "callback_data": "shipping"},
         {"text": "🏬 Самовивіз", "callback_data": "pickup"}],
        [{"text": "📊 Статистика", "callback_data": "stats"}],
        [{"text": "🛍 Відкрити магазин", "web_app": {"url": SHOP_URL}}],
    ]}


def send(chat_id, message, buttons=None):
    data = {"chat_id": chat_id, "text": str(message)[:4000]}
    if buttons:
        data["reply_markup"] = buttons
    return api("sendMessage", **data)


def format_order(order):
    products = "; ".join(
        "{} ×{} ({}, {})".format(
            str(item.get("name", "Товар"))[:50], item.get("qty", 1),
            str(item.get("color", "—"))[:25], str(item.get("size", "—"))[:25],
        ) for item in order.get("items", [])[:10]
    ) or "Товари не вказані"
    return "№ {} · {} грн\n{}\nСтатус: {}\nПокупець: {}\nТелефон: {}\nДоставка: {}\nАдреса: {}\nКоментар: {}".format(
        str(order.get("id", "—"))[:16], order.get("total", "—"), products,
        order.get("status", "—"), str(order.get("customer") or "—")[:70],
        str(order.get("phone") or "—")[:30], order.get("delivery", "—"),
        str(order.get("address") or "Самовивіз")[:250],
        str(order.get("comment") or "—")[:350],
    )


def notify(message):
    """Only verified admins receive test backend events, never unknown subscribers."""
    if not TOKEN:
        return 0
    recipients = admin_ids()
    if not recipients:
        print("SILVA Telegram: no admin IDs; test notice not sent", flush=True)
        return 0
    lines = [
        "🧪 SILVA — ТЕСТОВА ЗАЯВКА (не реальна покупка)",
        str(message.get("event", "Заявка")),
        "№ " + str(message.get("order", "—"))[:32],
        "Сума: " + str(message.get("total", "—")) + " грн",
        "Доставка: " + str(message.get("delivery", "—")),
        "Адреса: " + str(message.get("address", "—"))[:250],
        "Покупець: " + str(message.get("customer") or "—")[:70],
        "Телефон: " + str(message.get("phone") or "—")[:30],
        "Тип: " + str(message.get("type") or "—")[:25],
        "Коментар: " + str(message.get("comment") or "—")[:350],
    ]
    for item in message.get("items", [])[:10]:
        lines.append("• {} ×{} · {} · {}".format(
            str(item.get("name", "Костюм"))[:50], item.get("qty", 1),
            str(item.get("color", "—"))[:25], str(item.get("size", "—"))[:25],
        ))
    delivered = 0
    for user_id in recipients:
        try:
            send(user_id, "\n".join(lines))
            delivered += 1
        except Exception:
            print("SILVA Telegram: test notice delivery failed", flush=True)
    return delivered


def report(command, get_orders):
    orders = list(get_orders())
    if command == "stats":
        return "🧪 Тестовий режим\nЗаявок: {}\nРеальні оплати ще не підключено.".format(len(orders))
    if command == "paid":
        orders = [o for o in orders if o.get("paid") or o.get("status") == "Тестова оплата підтверджена"]
    elif command == "shipping":
        orders = [o for o in orders if o.get("status") in ("Підтверджено", "Тестова оплата підтверджена")]
    elif command == "pickup":
        orders = [o for o in orders if "самовив" in str(o.get("delivery", "")).lower()]
    titles = {"orders": "Останні тестові заявки", "paid": "Тестові оплати",
              "shipping": "Очікують відправлення", "pickup": "Самовивіз"}
    heading = titles.get(command, "Заявки")
    return ("🧪 " + heading + "\n\n" +
            ("\n\n".join(format_order(o) for o in orders[-5:]) if orders else "Поки немає записів."))[:4000]


def handle_update(update, get_orders):
    callback = update.get("callback_query")
    if callback:
        user_id = (callback.get("from") or {}).get("id")
        chat = ((callback.get("message") or {}).get("chat") or {})
        if chat.get("type") != "private":
            return
        try:
            api("answerCallbackQuery", callback_query_id=callback["id"])
        except Exception:
            print("SILVA Telegram: callback acknowledgement failed", flush=True)
        command = callback.get("data", "")
        if is_admin(user_id) and command in ("orders", "paid", "shipping", "pickup", "stats"):
            send(chat["id"], report(command, get_orders), admin_buttons())
        else:
            send(chat["id"], "Доступ до заявок лише для Лори та Гліба. Надішли /id для свого Telegram ID.")
        return

    message = update.get("message") or {}
    chat = message.get("chat") or {}
    user_id = (message.get("from") or {}).get("id")
    if chat.get("type") != "private" or not isinstance(user_id, int):
        return
    chat_id = chat["id"]
    command = str(message.get("text", "")).split(" ", 1)[0].split("@", 1)[0].lower()
    if command in ("/id", "/me"):
        send(chat_id, "Твій Telegram ID: {}\nЦе номер для налаштування доступу до адмінкнопок.".format(user_id))
    elif command in ("/start", "/help", "/menu", ""):
        send(chat_id, "SILVA BUSINESS 🖤\nМагазин і Telegram-канал — нижче.\n/id — дізнатися свій ID.", shop_buttons())
        if is_admin(user_id):
            send(chat_id, "🔐 Панель керування · тестові заявки\nДоступ лише для Лори та Гліба.", admin_buttons())
    elif command == "/shop":
        send(chat_id, "Відкрити каталог SILVA:", shop_buttons())
    elif command in ("/orders", "/paid", "/shipping", "/pickup", "/stats"):
        if is_admin(user_id):
            send(chat_id, report(command[1:], get_orders), admin_buttons())
        else:
            send(chat_id, "Ця команда доступна лише власникам. Надішли /id, щоб дізнатися свій Telegram ID.")
    else:
        send(chat_id, "Доступні команди: /start, /shop, /id, /help", shop_buttons())


def start():
    if not TOKEN:
        print("SILVA Telegram: token not configured; webhook inactive", flush=True)
        return

    def register_webhook():
        try:
            api("setWebhook", url=WEBHOOK_URL, secret_token=WEBHOOK_SECRET,
                allowed_updates=["message", "callback_query"])
            print("SILVA Telegram webhook configured", flush=True)
        except Exception:
            print("SILVA Telegram webhook registration failed: {} status={}".format(type(__import__("sys").exc_info()[1]).__name__, getattr(__import__("sys").exc_info()[1], "code", "none")), flush=True)

    threading.Thread(target=register_webhook, daemon=True).start()
