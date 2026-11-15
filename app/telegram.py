"""Telegram alerts. One shared bot (token in the server environment). Each person links their own chat:
the app gives a link t.me/<bot>?start=<one-time code>; the bot sees /start <code> and ties that chat to the account.
"""
import threading

from . import config, users

MAX_TEXT = 3800


def ready():
    return bool(config.TELEGRAM_BOT_TOKEN)


def link_ready():
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_BOT_USERNAME)


def _url(method):
    return f"{config.TELEGRAM_API}/bot{config.TELEGRAM_BOT_TOKEN}/{method}"


def send(chat_id, text, session=None, silent=False):
    """Plain text message. Returns 'ok', 'blocked' (chat gone / bot blocked), 'retry' or 'error'."""
    import requests
    s = session or requests
    if not ready():
        return "error"
    try:
        r = s.post(_url("sendMessage"), json=dict({"chat_id": chat_id, "text": text[:MAX_TEXT],
                                                   "disable_web_page_preview": True}, **({"disable_notification": True} if silent else {})), timeout=15)
    except (OSError, ValueError):
        return "error"
    if r.status_code == 200:
        return "ok"
    if r.status_code in (400, 403):                 # 403 = blocked the bot, 400 = chat not found
        return "blocked"
    if r.status_code == 429 or r.status_code >= 500:
        return "retry"
    return "error"


def link_url(token):
    return f"https://t.me/{config.TELEGRAM_BOT_USERNAME}?start={token}"


# ---------------------------------------------------------------- reading what people send to the bot
def handle_update(upd, session=None):
    """One update from getUpdates. Handles /start <code>, /start and /stop."""
    msg = upd.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat = (msg.get("chat") or {}).get("id")
    if chat is None or (msg.get("chat") or {}).get("type") != "private" or not text.startswith("/"):
        return
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    arg = arg.strip()
    if cmd == "/start" and arg:
        email = users.link_telegram(arg, chat)
        if email:
            send(chat, f"Linked to {email}. You will get an alert here when a pattern forms on your pairs and "
                       f"timeframes.\nSend /stop to unlink.\n{config.NOTICE}", session)
        else:
            send(chat, "That link has expired or was already used. Open the app, go to Alerts and tap Link Telegram "
                       "again.", session)
    elif cmd == "/start":
        send(chat, f"{config.APP_NAME} sends pattern alerts. To link this chat, open the app, go to Alerts and tap "
                   f"Link Telegram.\n{config.NOTICE}", session)
    elif cmd == "/stop":
        users.unlink_telegram(chat_id=chat)
        send(chat, "Unlinked. You will not get alerts here any more.", session)


def poll_once(session=None, timeout=25):
    """Fetch and handle new updates. Returns how many were handled."""
    import requests
    s = session or requests
    offset = int(users.kv_get("tg_offset", "0") or 0)
    try:
        r = s.get(_url("getUpdates"), params={"offset": offset, "timeout": timeout,
                                              "allowed_updates": '["message"]'}, timeout=timeout + 10)
        data = r.json() if r.status_code == 200 else {}
    except (OSError, ValueError):
        return 0
    n = 0
    for upd in data.get("result", []):
        try:
            handle_update(upd, session)
        except Exception:      # noqa: BLE001 - one bad message must not stop the others
            pass
        offset = max(offset, int(upd["update_id"]) + 1)
        n += 1
    users.kv_set("tg_offset", str(offset))
    return n


class Poller:
    def __init__(self, session=None):
        self.session = session
        self.stop_flag = threading.Event()
        self.thread = None

    def loop(self):
        while not self.stop_flag.is_set():
            try:
                poll_once(self.session)
            except Exception:      # noqa: BLE001
                pass
            self.stop_flag.wait(1.0)

    def start(self):
        if not link_ready():
            return False
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.stop_flag.set()

