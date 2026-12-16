import os
import time
import requests
import yfinance as yf
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

# === ПОРТ ДЛЯ RENDER ===
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"OK")
    def log_message(self, *a): pass
def keep_alive():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), H).serve_forever()
threading.Thread(target=keep_alive, daemon=True).start()

TOKEN = os.getenv("TOKEN")
CHAT_ID = os.getenv("CHAT_ID", "")

def send(msg, keyboard=False):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    data = {"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}
    if keyboard:
        data["reply_markup"] = {"keyboard": [[{"text": "🔍 ПРОВЕРИТЬ ЗОЛОТО"}]], "resize_keyboard": True}
    try:
        requests.post(url, json=data, timeout=10)
    except: pass

def get_data(tf, period="5d"):
    df = yf.download("PAXG-USD", period=period, interval=tf, progress=False)
    try:
        df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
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

def find_wick(df):
    if len(df) < 2: return False
    c = df.iloc[-1]
    body = abs(c['Close'] - c['Open'])
    up_wick = c['High'] - max(c['Close'], c['Open'])
    down_wick = min(c['Close'], c['Open']) - c['Low']
    if body == 0: return False
    if up_wick > body * 2: return "Фитиль сверху"
    if down_wick > body * 2: return "Фитиль снизу"
    return False

def find_false_breakout(df):
    if len(df) < 5: return False
    prev_high = df['High'].iloc[-5:-1].max()
    prev_low = df['Low'].iloc[-5:-1].min()
    last = df.iloc[-1]
    if df['High'].iloc[-2] > prev_high and last['Close'] < prev_high:
        return "Ложный пробой вверх"
    if df['Low'].iloc[-2] < prev_low and last['Close'] > prev_low:
        return "Ложный пробой вниз"
    return False

def find_liquidity(df):
    if len(df) < 10: return False
    highs = df['High'].iloc[-10:]
    lows = df['Low'].iloc[-10:]
    if (highs.max() - highs.min()) / highs.max() < 0.001:
        return "Ликвидность сверху"
    if (lows.max() - lows.min()) / lows.max() < 0.001:
        return "Ликвидность снизу"
    return False

def find_fvl(df):
    if len(df) < 5: return False
    gap_up = df['Low'].iloc[-3] > df['High'].iloc[-5]
    gap_down = df['High'].iloc[-3] < df['Low'].iloc[-5]
    price = df['Close'].iloc[-1]
    if gap_up and df['High'].iloc[-5] < price < df['Low'].iloc[-3]:
        return "FVL - цена в гэпе"
    if gap_down and df['Low'].iloc[-5] > price > df['High'].iloc[-3]:
        return "FVL - цена в гэпе"
    return False

def find_zone(df):
    if len(df) < 5: return False
    gap_up = df['Low'].iloc[-2] > df['High'].iloc[-4]
    gap_down = df['High'].iloc[-2] < df['Low'].iloc[-4]
    if gap_up: return "Зона: Imbalance вверх"
    if gap_down: return "Зона: Imbalance вниз"
    return False

def check_pair(df_fast, label):
    c = find_choch(df_fast)
    i = find_ifvg(df_fast)
    w = find_wick(df_fast)
    f = find_false_breakout(df_fast)
    liq = find_liquidity(df_fast)
    fvl = find_fvl(df_fast)
    zone = find_zone(df_fast)
    r = f"<b>{label}:</b>\n"
    r += f"Зона: {zone if zone else 'нет'}\n"
    r += f"Ликвидность: {liq if liq else 'нет'}\n"
    r += f"FVL: {fvl if fvl else 'нет'}\n"
    r += f"Фитиль: {w if w else 'нет'}\n"
    r += f"Ложный пробой: {f if f else 'нет'}\n"
    r += f"iFVG: {i if i else 'нет'}\n"
    r += f"CHoCH: {c if c else 'нет'}\n"
    if zone and c and i:
        d = "ВВЕРХ" if "ВВЕРХ" in c else "ВНИЗ"
        r += f"<b>✅ ЗОНА: 2 подтверждения! Вход {d}</b>\n"
    elif liq and w and f and i and c:
        d = "ВВЕРХ" if "ВВЕРХ" in c else "ВНИЗ"
        r += f"<b>✅ ЛИКВИДНОСТЬ: 4 подтверждения! Вход {d}</b>\n"
    else:
        r += "ЖДИ - нет полных подтверждений\n"
    r += "\n"
    return r

def check_signal():
    df_1h = get_data("1h")
    df_5m = get_data("5m")
    df_15m = get_data("15m")
    price = float(df_1h['Close'].iloc[-1])
    r = f"GOLD: {price:.1f}\n\n"
    r += check_pair(df_5m, "1H -> 5M")
    r += check_pair(df_15m, "4H -> 15M")
    return r

print("Бот дочки запущен - полная версия...")
offset = 0
last = ""
while True:
    try:
        upd = requests.get(f"https://api.telegram.org/bot{TOKEN}/getUpdates?timeout=10&offset={offset}").json()
        for u in upd.get("result", []):
            offset = u['update_id'] + 1
            msg = u.get("message", {})
            txt = msg.get("text", "")
            if msg.get("chat", {}).get("id"):
                CHAT_ID = str(msg.get("chat", {}).get("id", ""))
            if txt in ["/start", "🔍 ПРОВЕРИТЬ ЗОЛОТО", "Проверить"]:
                send(check_signal(), keyboard=True)
        sig = check_signal()
        if "✅" in sig and sig != last:
            if CHAT_ID:
                send("🚨 АВТОСИГНАЛ ДОЧКИ!\n\n" + sig, keyboard=True)
            last = sig
    except Exception as e:
        print("Ошибка:", e)
    time.sleep(60)
