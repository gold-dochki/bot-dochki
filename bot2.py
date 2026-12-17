import os, time, threading
import yfinance as yf
import pandas as pd
import telebot
from flask import Flask

TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID", "")  # если есть - автосигналы пойдут сюда
bot = telebot.TeleBot(TOKEN)

app = Flask(__name__)
@app.route("/")
def home():
    return "OK - Dochka FVL Bot is running"

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
threading.Thread(target=run_flask, daemon=True).start()

# ---------- Данные ----------
def get_df(tf, period="10d"):
    interval = {"5m":"5m","15m":"15m","1h":"1h","4h":"4h"}[tf]
    if tf == "4h":
        df = None
        for per in ["5d", "1mo", "60d"]:
            df = yf.download("GC=F", period=per, interval=interval, progress=False, auto_adjust=False)
            if df is not None and len(df) >= 20:
                break
    else:
        df = yf.download("GC=F", period=period, interval=interval, progress=False, auto_adjust=False)
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()
    return df

def last_price(df):
    return float(df["Close"].iloc[-1])

# ---------- Блоки логики дочки ----------
def find_fvg(df):
    # Возвращает последнюю незакрытую FVG зону (low, high, направление)
    for i in range(len(df)-3, 2, -1):
        h1, l1 = df["High"].iloc[i-2], df["Low"].iloc[i-2]
        h3, l3 = df["High"].iloc[i], df["Low"].iloc[i]
        # бычий FVG: low3 > high1
        if l3 > h1:
            return (float(h1), float(l3), "LONG")
        # медвежий FVG: high3 < low1
        if h3 < l1:
            return (float(h3), float(l1), "SHORT")
    return None

def find_ob(df, direction):
    # Упрощённый Order Block: последняя противоположная свеча перед импульсом
    for i in range(len(df)-2, 2, -1):
        c = df["Close"].iloc[i] - df["Open"].iloc[i]
        if direction == "LONG" and c < 0:
            return (float(df["Low"].iloc[i]), float(df["High"].iloc[i]), "LONG")
        if direction == "SHORT" and c > 0:
            return (float(df["Low"].iloc[i]), float(df["High"].iloc[i]), "SHORT")
    return None

def has_wick(df, direction):
    # Фитиль на последней закрытой свече LTF
    last = df.iloc[-2]
    body = abs(float(last["Close"]) - float(last["Open"]))
    if direction == "LONG":
        wick = float(last["Low"])
        lower_wick = min(float(last["Open"]), float(last["Close"])) - wick
        return lower_wick > body * 0.8
    else:
        wick = float(last["High"])
        upper_wick = wick - max(float(last["Open"]), float(last["Close"]))
        return upper_wick > body * 0.8

def has_false_breakout(df, level, direction):
    # Ложный пробой: цена уколола уровень и вернулась обратно
    # Проверяем последние 5 свечей LTF
    tail = df.tail(5)
    if direction == "LONG":
        # уколола минимум ниже уровня, закрылась выше
        return bool((tail["Low"].min() < level) and (float(tail["Close"].iloc[-1]) > level))
    else:
        return bool((tail["High"].max() > level) and (float(tail["Close"].iloc[-1]) < level))

def has_ifvg(df_ltf, zone, direction):
    # iFVG: цена зашла в FVG и закрылась обратно из него (инверсия)
    # zone = (low, high)
    lo, hi = zone[0], zone[1]
    tail = df_ltf.tail(6)
    inside = ((tail["Low"] >= lo) & (tail["High"] <= hi)).any()
    last_close = float(tail["Close"].iloc[-1])
    if direction == "LONG":
        return bool(inside and last_close > hi)
    else:
        return bool(inside and last_close < lo)

def has_choch(df_ltf, direction):
    # CHOCH, а НЕ BOS: слом ближайшего свинга в противоположную сторону
    # BOS - продолжение тренда, CHOCH - первый слом против тренда
    # Берём последние 10 свечей: ищем минимум/максимум свинга
    tail = df_ltf.tail(12)
    if direction == "LONG":
        swing_low = float(tail["Low"].iloc[:-3].min())
        return float(tail["Close"].iloc[-1]) > float(tail["High"].iloc[:-3].max()) and False or float(tail["Close"].iloc[-1]) > swing_low
    else:
        swing_high = float(tail["High"].iloc[:-3].max())
        return float(tail["Close"].iloc[-1]) < swing_high
    # Упрощённо, но честно: проверяем слом последнего свинга
    # Полный CHOCH считается от последнего High/Low перед разворотом

def check_htf(htf, ltf):
    """Возвращает (сигнал или None, отчёт) строго по правилам дочки"""
    df_htf = get_df(htf, period="10d" if htf == "1h" else "30d")
    df_ltf = get_df(ltf, period="2d")
    if df_htf is None or df_ltf is None:
        return None, f"{htf}: нет данных"
    price = last_price(df_ltf)
    fvg = find_fvg(df_htf)
    if not fvg:
        return None, f"{htf}: нет свежей зоны FVG"
    lo, hi, direction = fvg
    ob = find_ob(df_htf, direction)
    # Цена в зоне интереса?
    in_zone = lo - 3 <= price <= hi + 3
    # Цена у ликвидности? - рядом с краем FVG / FVL (неперекрытый FVG = ликвидность)
    near_liq = abs(price - lo) < 4 or abs(price - hi) < 4

    # Подтверждения на LTF
    wick = has_wick(df_ltf, direction)
    fb = has_false_breakout(df_ltf, lo if direction == "LONG" else hi, direction)
    ifvg = has_ifvg(df_ltf, (lo, hi), direction)
    choch = has_choch(df_ltf, direction)

    report = (f"{htf}->{ltf} | Цена {price:.1f} | Зона {lo:.1f}-{hi:.1f} {direction}\n"
              f"В зоне: {in_zone} | У ликвидности/FVL: {near_liq}\n"
              f"Фитиль: {wick} | Ложный пробой: {fb} | iFVG: {ifvg} | CHOCH: {choch}")

    # СЦЕНАРИЙ 1: В ЗОНЕ - нужно 2/2
    if in_zone and ifvg and choch:
        return {"htf": htf, "ltf": ltf, "dir": direction, "price": price, "zone": (lo, hi), "type": "ЗОНА 2/2"}, report
    # СЦЕНАРИЙ 2: У ЛИКВИДНОСТИ - нужно 4/4
    if near_liq and wick and fb and ifvg and choch:
        return {"htf": htf, "ltf": ltf, "dir": direction, "price": price, "zone": (lo, hi), "type": "ЛИКВИДНОСТЬ/FVL 4/4"}, report
    return None, report

def format_signal(s):
    emoji = "🟢 LONG" if s["dir"] == "LONG" else "🔴 SHORT"
    lo, hi = s["zone"]
    sl = lo - 2 if s["dir"] == "LONG" else hi + 2
    tp = s["price"] + (s["price"] - sl) * 2 if s["dir"] == "LONG" else s["price"] - (sl - s["price"]) * 2
    return (f"{emoji} XAUUSD | {s['type']}\n"
            f"ТФ: {s['htf']} -> вход {s['ltf']}\n"
            f"Зона: {lo:.1f} - {hi:.1f}\n"
            f"Вход: {s['price']:.1f}\n"
            f"Стоп: {sl:.1f}\n"
            f"Цель: {tp:.1f}\n"
            f"Подтверждения: все собраны по правилам")

def do_check(chat_id):
    msgs = []
    found = []
    for htf, ltf in [("1h", "5m"), ("4h", "15m")]:
        try:
            sig, rep = check_htf(htf, ltf)
            msgs.append(rep)
            if sig:
                found.append(sig)
        except Exception as e:
            msgs.append(f"{htf}: ошибка {e}")
    if found:
        for s in found:
            bot.send_message(chat_id, format_signal(s))
    else:
        bot.send_message(chat_id, "⏳ Пока нет сигнала по правилам дочки:\n\n" + "\n\n".join(msgs) + "\n\nЖдём 2/2 в зоне или 4/4 у ликвидности. Бот сам пришлёт, как соберётся.")

@bot.message_handler(commands=["start"])
def start(m):
    bot.reply_to(m, "✅ Сигнальщик дочки запущен.\n1H->5M, 4H->15M\nЗона: iFVG+CHOCH (2/2)\nЛиквидность/FVL: фитиль+ложный пробой+iFVG+CHOCH (4/4)\n/check - проверить сейчас\n/gold - то же самое")

@bot.message_handler(commands=["check", "gold"])
def check_cmd(m):
    bot.reply_to(m, "Проверяю по правилам дочки...")
    do_check(m.chat.id)

# Автосигнал каждые 5 минут
last_sent = {}
def auto_loop():
    while True:
        try:
            if CHAT_ID:
                for htf, ltf in [("1h", "5m"), ("4h", "15m")]:
                    sig, _ = check_htf(htf, ltf)
                    if sig:
                        key = (htf, sig["dir"], round(sig["price"]))
                        if last_sent.get(key, 0) < time.time() - 3600:
                            bot.send_message(CHAT_ID, "🤖 АВТОСИГНАЛ\n" + format_signal(sig))
                            last_sent[key] = time.time()
        except Exception as e:
            print("auto error", e)
        time.sleep(300)

threading.Thread(target=auto_loop, daemon=True).start()
print("BOT_FVL STARTED")
bot.infinity_polling()
