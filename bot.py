import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

def keep_alive():
    port = int(os.environ.get("PORT", 10000))
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Bot is alive")
        def log_message(self, *a):
            pass
    HTTPServer(("0.0.0.0", port), H).serve_forever()

threading.Thread(target=keep_alive, daemon=True).start()
import time, requests, yfinance as yf, os
TOKEN = os.getenv("TOKEN")
CHAT_FILE = "chat_id.txt"

def load_chat():
    try:
        with open(CHAT_FILE) as f: return f.read().strip()
    except: return ""

def save_chat(cid):
    with open(CHAT_FILE, "w") as f: f.write(str(cid))

CHAT_ID = load_chat()

def send(msg, cid=None):
    cid = cid or CHAT_ID
    if not cid: return
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    try: requests.post(url, json={"chat_id": cid, "text": msg, "parse_mode": "HTML"}, timeout=10)
    except: pass

def get_data(tf):
    df = yf.download("PAXG-USD", period="5d", interval=tf, progress=False)
    try: df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    except: pass
    return df

def find_choch(df):
    if len(df) < 10: return None
    last = df.iloc[-1]
    prev_high = df['High'].iloc[-10:-1].max()
    prev_low = df['Low'].iloc[-10:-1].min()
    if last['Close'] > prev_high: return "CHoCH ВВЕРХ"
    if last['Close'] < prev_low: return "CHoCH ВНИЗ"
    return None

def find_ifvg(df):
    if len(df) < 5: return False
    gap_up = df['Low'].iloc[-2] > df['High'].iloc[-4]
    gap_down = df['High'].iloc[-2] < df['Low'].iloc[-4]
    price = df['Close'].iloc[-1]
    if gap_up and price < df['Low'].iloc[-2]: return "iFVG ВВЕРХ"
    if gap_down and price > df['High'].iloc[-2]: return "iFVG ВНИЗ"
    return False

def check_signal():
    df_1h = get_data("1h"); df_5m = get_data("5m"); df_15m = get_data("15m")
    price = float(df_1h['Close'].iloc[-1])
    r = f"🟡 <b>GOLD: {price:.1f}</b>\n\n"
    c5 = find_choch(df_5m); i5 = find_ifvg(df_5m)
    r += f"<b>1H -&gt; 5M:</b>\nCHoCH: {c5 if c5 else 'нет'}\n iFVG: {i5 if i5 else 'нет'}\n"
    if c5 and i5:
        d = "ВВЕРХ 🟢" if "ВВЕРХ" in c5 else "ВНИЗ 🔴"
        r += f"<b>✅ ЗОНА: 2 подтверждения! Вход {d}</b>\n\n"
    else: r += "ЖДИ - нет 2-х подтверждений\n\n"
    c15 = find_choch(df_15m); i15 = find_ifvg(df_15m)
    r += f"<b>4H -&gt; 15M:</b>\nCHoCH: {c15 if c15 else 'нет'}\n iFVG: {i15 if i15 else 'нет'}\n"
    if c15 and i15:
        d = "ВВЕРХ 🟢" if "ВВЕРХ" in c15 else "ВНИЗ 🔴"
        r += f"<b>✅ ЗОНА: 2 подтверждения! Вход {d}</b>\n"
    else: r += "ЖДИ\n"
    r += "\n<i>FVL: у ликвидности ждем 4: Фитиль + Ложный пробой + iFVG + CHoCH</i>"
    return r

print("Бот дочки запущен в облаке...")
offset = 0; last = ""
while True:
    try:
        upd = requests.get(f"https://api.telegram.org/bot{TOKEN}/getUpdates?timeout=10&offset={offset}").json()
        for u in upd.get("result", []):
            offset = u['update_id'] + 1
            msg = u.get("message", {}); txt = msg.get("text", "")
            CHAT_ID = str(msg.get("chat", {}).get("id", ""))
            save_chat(CHAT_ID)
            if txt in ["/start", "🔍 ПРОВЕРИТЬ ЗОЛОТО", "Проверить"]:
                send(check_signal())
        sig = check_signal()
        if "✅ ЗОНА" in sig and sig != last:
            if CHAT_ID: send("🚨 <b>АВТОСИГНАЛ ДОЧКИ!</b>\n\n" + sig)
            last = sig
    except Exception as e: print("Ошибка:", e)
    time.sleep(60)
