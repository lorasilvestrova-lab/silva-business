"""SILVA test bot. Order information is restricted to explicit Telegram user IDs."""

import hashlib
import hmac
import json
import os
import re
import threading
import urllib.request
import urllib.error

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


def order_buttons(order):
    """Buttons never contain personal data or a secret, only an order UUID."""
    order_id = str(order.get("id", ""))
    if not re.fullmatch(r"[a-f0-9-]{36}", order_id, re.I):
        return admin_buttons()
    status = str(order.get("status", ""))
    pickup = "самовив" in str(order.get("delivery", "")).lower()
    actions = []
    if status in ("Нова тестова заявка", "Очікує підтвердження наявності"):
        actions.append(("✅ Підтвердити", "confirm"))
    elif status == "Підтверджено":
        actions.append(("🏬 Готовий до видачі", "pickup_ready") if pickup else ("📦 Підготувати", "prepare"))
    elif status == "Готується до відправлення" and not pickup:
        actions.append(("🚚 Відправлено", "ship"))
    if not pickup and status in ("Готується до відправлення", "Відправлено"):
        actions.append(("✏️ Змінити ТТН" if order.get("ttn") else "🔢 Додати ТТН", "ttn"))
    if status not in ("Відправлено", "Скасовано"):
        actions.append(("❌ Скасувати", "cancel"))
    keyboard = [[{"text": title, "callback_data": "order:{}:{}".format(order_id, action)}]
                for title, action in actions]
    keyboard.append([{"text": "📦 До списку заявок", "callback_data": "orders"}])
    return {"inline_keyboard": keyboard}


def order_list_buttons(command, get_orders):
    result = admin_buttons()
    if command not in ("orders", "paid", "shipping", "pickup"):
        return result
    rows = []
    for order in filtered_orders(command, get_orders)[-5:][::-1]:
        order_id = str(order.get("id", ""))
        if re.fullmatch(r"[a-f0-9-]{36}", order_id, re.I):
            rows.append([{"text": "⚙️ Заявка № {}".format(order_id[:8]),
                          "callback_data": "view:" + order_id}])
    return {"inline_keyboard": rows + result["inline_keyboard"]}


def change_site_status(order_id, action, ttn=None):
    key = os.getenv("SILVA_ORDER_BRIDGE_KEY", "").strip()
    bypass = os.getenv("SILVA_SITE_BYPASS_TOKEN", "").strip()
    if not key or not bypass:
        raise RuntimeError("Службове з'єднання ще не налаштовано")
    payload = {"id": order_id, "action": action}
    if ttn is not None:
        payload["ttn"] = ttn
    request = urllib.request.Request(
        SHOP_URL.rstrip("/") + "/api/internal/orders",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Silva-Bridge-Key": key,
                 "OAI-Sites-Authorization": "Bearer " + bypass},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        # Keep secrets and personal information out of logs and error messages.
        raise RuntimeError("Дія недоступна (HTTP {})".format(error.code)) from None
    if not data.get("ok") or not isinstance(data.get("order"), dict):
        raise RuntimeError("Сайт не підтвердив зміну статусу")
    return data["order"]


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
    result = "№ {} · {} грн\n{}\nСтатус: {}\nПокупець: {}\nТелефон: {}\nДоставка: {}\nАдреса: {}\nКоментар: {}".format(
        str(order.get("id", "—"))[:16], order.get("total", "—"), products,
        order.get("status", "—"), str(order.get("customer") or "—")[:70],
        str(order.get("phone") or "—")[:30], order.get("delivery", "—"),
        str(order.get("address") or "Самовивіз")[:250],
        str(order.get("comment") or "—")[:350],
    )
    if order.get("ttn"):
        result += "\nТТН Нової пошти: " + str(order["ttn"])[:20]
    return result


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
            order_id = str(message.get("order", ""))
            buttons = order_buttons({"id": order_id, "status": "Нова тестова заявка", "delivery": message.get("delivery", "")}) if re.fullmatch(r"[a-f0-9-]{36}", order_id, re.I) else None
            send(user_id, "\n".join(lines), buttons)
            delivered += 1
        except Exception:
            print("SILVA Telegram: test notice delivery failed", flush=True)
    return delivered


def filtered_orders(command, get_orders):
    orders = list(get_orders())
    if command == "orders":
        orders = [o for o in orders if o.get("status") in ("Нова тестова заявка", "Очікує підтвердження наявності")]
    elif command == "paid":
        orders = [o for o in orders if o.get("paid") or o.get("status") == "Тестова оплата підтверджена"]
    elif command == "shipping":
        orders = [o for o in orders if o.get("status") in ("Підтверджено", "Готується до відправлення", "Тестова оплата підтверджена") and "самовив" not in str(o.get("delivery", "")).lower()]
    elif command == "pickup":
        orders = [o for o in orders if "самовив" in str(o.get("delivery", "")).lower() and o.get("status") != "Скасовано"]
    return orders


def report(command, get_orders):
    orders = list(get_orders())
    if command == "stats":
        return ("📊 SILVA · тестова статистика\n"
                "Усього заявок: {}\nНові: {}\nОчікують відправлення: {}\n"
                "Відправлено: {}\nСкасовано: {}\n"
                "Сума тестових заявок: {} грн\n\n"
                "🧪 Це не реальні продажі. Оплата ще не підключена.").format(
                    len(orders), len([o for o in orders if o.get("status") in ("Нова тестова заявка", "Очікує підтвердження наявності")]),
                    len([o for o in orders if o.get("status") in ("Підтверджено", "Готується до відправлення")]),
                    len([o for o in orders if o.get("status") == "Відправлено"]),
                    len([o for o in orders if o.get("status") == "Скасовано"]),
                    sum(int(o.get("total", 0)) for o in orders if isinstance(o.get("total"), (int, float))))
    orders = filtered_orders(command, lambda: orders)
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
        if not is_admin(user_id):
            send(chat["id"], "Доступ до заявок лише для Лори та Гліба. Надішли /id для свого Telegram ID.")
        elif command in ("orders", "paid", "shipping", "pickup", "stats"):
            send(chat["id"], report(command, get_orders), order_list_buttons(command, get_orders))
        elif command.startswith("view:"):
            order_id = command[5:]
            order = next((o for o in get_orders() if o.get("id") == order_id), None)
            if order:
                send(chat["id"], "🧪 Заявка з SILVA\n" + format_order(order), order_buttons(order))
            else:
                send(chat["id"], "Заявку не знайдено. Онови список кнопкою «Нові заявки».", admin_buttons())
        elif command.startswith("order:") and command.endswith(":ttn"):
            parts = command.split(":", 2)
            order_id = parts[1] if len(parts) == 3 else ""
            order = next((o for o in get_orders() if o.get("id") == order_id), None)
            if (not re.fullmatch(r"[a-f0-9-]{36}", order_id, re.I) or not order
                    or "самовив" in str(order.get("delivery", "")).lower()
                    or order.get("status") not in ("Готується до відправлення", "Відправлено")):
                send(chat["id"], "Для цієї заявки ТТН зараз недоступний.", admin_buttons())
            else:
                send(chat["id"],
                     "🔢 Введи ТТН для заявки {}.\nНадішли 14 цифр із квитанції Нової пошти. "
                     "Номер буде збережено, а заявку позначено як відправлену.".format(order_id),
                     {"force_reply": True, "input_field_placeholder": "14 цифр ТТН"})
        elif command.startswith("order:"):
            parts = command.split(":", 2)
            if len(parts) != 3 or not re.fullmatch(r"[a-f0-9-]{36}", parts[1], re.I) or parts[2] not in ("confirm", "prepare", "ship", "pickup_ready", "cancel"):
                send(chat["id"], "Некоректна дія", admin_buttons())
            else:
                try:
                    order = change_site_status(parts[1], parts[2])
                    send(chat["id"], "✅ Статус тестової заявки змінено!\n" + format_order(order), order_buttons(order))
                except Exception:
                    send(chat["id"], "Не вдалося змінити статус. Можливо, потрібен попередній крок. Відкрий заявку знову.", admin_buttons())
        else:
            send(chat["id"], "Невідома команда", admin_buttons())
        return

    message = update.get("message") or {}
    chat = message.get("chat") or {}
    user_id = (message.get("from") or {}).get("id")
    if chat.get("type") != "private" or not isinstance(user_id, int):
        return
    chat_id = chat["id"]
    prompt = str((message.get("reply_to_message") or {}).get("text") or "")
    ttn_prompt = re.match(r"^🔢 Введи ТТН для заявки ([a-f0-9-]{36})\.", prompt, re.I)
    if ttn_prompt:
        if not is_admin(user_id):
            send(chat_id, "ТТН можуть додавати лише Лора та Гліб.")
            return
        ttn = re.sub(r"[\s-]+", "", str(message.get("text") or ""))
        if not re.fullmatch(r"\d{14}", ttn):
            send(chat_id, prompt + "\n⚠️ ТТН має містити 14 цифр. Спробуй ще раз.",
                 {"force_reply": True, "input_field_placeholder": "14 цифр ТТН"})
            return
        try:
            order = change_site_status(ttn_prompt.group(1), "set_ttn", ttn=ttn)
            send(chat_id, "✅ ТТН збережено!\n" + format_order(order), order_buttons(order))
        except Exception:
            send(chat_id, "Не вдалося зберегти ТТН. Відкрий заявку й спробуй ще раз.", admin_buttons())
        return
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
            send(chat_id, report(command[1:], get_orders), order_list_buttons(command[1:], get_orders))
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
