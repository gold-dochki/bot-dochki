import os, asyncio
import yfinance as yf
import pandas as pd
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from flask import Flask
from threading import Thread

app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is alive!"

def run_flask():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

def keep_alive():
    Thread(target=run_flask, daemon=True).start()

TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = int(os.getenv("CHAT_ID", "0"))

# ========== БАЗА ==========
def get_df(interval, period):
    df = yf.download("GC=F", period=period, interval=interval, progress=False)
    if df.empty: return df
    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    return df

# ========== ЗОНЫ ИНТЕРЕСА на 1H / 4H ==========
def find_zones(df):
    # Ордер Блок: последняя бычья/медвежья свеча перед импульсом
    # Имбаланс: гэп между свечами (FVG)
    zones = []
    for i in range(2, len(df)-1):
        # Имбаланс бычий: Low[i] > High[i-2]
        if float(df['Low'].iloc[i]) > float(df['High'].iloc[i-2]):
            zones.append({"type": "Имбаланс", "low": float(df['High'].iloc[i-2]), "high": float(df['Low'].iloc[i]), "tf": "zone"})
        # Имбаланс медвежий: High[i] < Low[i-2]
        if float(df['High'].iloc[i]) < float(df['Low'].iloc[i-2]):
            zones.append({"type": "Имбаланс", "low": float(df['High'].iloc[i]), "high": float(df['Low'].iloc[i-2]), "tf": "zone"})
        # Ордер Блок бычий: медвежья свеча перед сильным ростом
        if float(df['Close'].iloc[i-1]) < float(df['Open'].iloc[i-1]) and float(df['Close'].iloc[i]) > float(df['Open'].iloc[i-1]) * 1.002:
            zones.append({"type": "Ордер Блок", "low": float(df['Low'].iloc[i-1]), "high": float(df['High'].iloc[i-1]), "tf": "zone"})
        # Ордер Блок медвежий
        if float(df['Close'].iloc[i-1]) > float(df['Open'].iloc[i-1]) and float(df['Close'].iloc[i]) < float(df['Open'].iloc[i-1]) * 0.998:
            zones.append({"type": "Ордер Блок", "low": float(df['Low'].iloc[i-1]), "high": float(df['High'].iloc[i-1]), "tf": "zone"})
    return zones

def price_in_zone(price, zones, tol=2.0):
    # Цена пришла в зону интереса?
    for z in zones[-10:]:
        if z["low"] - tol <= price <= z["high"] + tol:
            return z
    return None

def price_near_liquidity(price, df):
    # Ликвидность = равные High / Low, максимум/минимум сессии
    hi = float(df['High'].max())
    lo = float(df['Low'].min())
    tol = 3.0
    if abs(price - hi) <= tol:
        return f"Ликвидность сверху {hi:.1f}"
    if abs(price - lo) <= tol:
        return f"Ликвидность снизу {lo:.1f}"
    return None

# ========== ПОДТВЕРЖДЕНИЯ в 5М / 15М ==========
def find_choch(df):
    # CHoCH = слом структуры, НЕ BOS. Пробой последнего High/Low с закрытием
    if len(df) < 20: return False
    close = float(df['Close'].iloc[-1])
    prev_hi = float(df['High'].iloc[-20:-1].max())
    prev_lo = float(df['Low'].iloc[-20:-1].min())
    return close > prev_hi or close < prev_lo

def find_ifvg(df):
    # iFVG: имбаланс, который цена перекрыла
    if len(df) < 5: return False
    for i in range(len(df)-3, len(df)-1):
        if i < 2: continue
        if float(df['Low'].iloc[i]) > float(df['High'].iloc[i-2]) or float(df['High'].iloc[i]) < float(df['Low'].iloc[i-2]):
            return True
    return False

def find_wick(df):
    last = df.iloc[-1]
    body = abs(float(last['Close']) - float(last['Open']))
    if body == 0: body = 0.1
    up = float(last['High']) - max(float(last['Close']), float(last['Open']))
    dn = min(float(last['Close']), float(last['Open'])) - float(last['Low'])
    return up > body * 1.5 or dn > body * 1.5

def find_false_break(df):
    # Ложный пробой: был пробой, но закрытие вернулось внутрь
    if len(df) < 21: return False
    # Пробой был на прошлой свече, сейчас закрытие внутри
    prev_close = float(df['Close'].iloc[-2])
    cur_close = float(df['Close'].iloc[-1])
    prev_hi = float(df['High'].iloc[-21:-2].max())
    prev_lo = float(df['Low'].iloc[-21:-2].min())
    was_break = prev_close > prev_hi or prev_close < prev_lo
    back_inside = prev_lo <= cur_close <= prev_hi
    return was_break and back_inside

# ========== АНАЛИЗ ==========
def analyze():
    df_5m = get_df("5m", "2d")
    df_15m = get_df("15m", "5d")
    df_1h = get_df("60m", "10d")
    df_4h = get_df("240m", "1mo")
    if df_5m.empty: return None

    price = float(df_5m['Close'].iloc[-1])

    # Зоны на 1H и 4H
    zone_1h = price_in_zone(price, find_zones(df_1h))
    zone_4h = price_in_zone(price, find_zones(df_4h))
    zone = zone_1h or zone_4h

    # Ликвидность
    liq = price_near_liquidity(price, df_1h) or price_near_liquidity(price, df_4h)

    # Подтверждения в 5М (вход) и 15М (для 4H)
    choch_5 = find_choch(df_5m)
    ifvg_5 = find_ifvg(df_5m)
    choch_15 = find_choch(df_15m)
    ifvg_15 = find_ifvg(df_15m)

    # FVL подтверждения
    wick = find_wick(df_5m)
    false_break = find_false_break(df_5m)

    # --- СЦЕНАРИЙ А: ЗОНА ИНТЕРЕСА -> нужно 2 ---
    zone_signal = False
    if zone:
        # 1H -> 5M
        ok_1h = choch_5 and ifvg_5
        # 4H -> 15M
        ok_4h = choch_15 and ifvg_15
        zone_signal = ok_1h or ok_4h

    # --- СЦЕНАРИЙ Б: ЛИКВИДНОСТЬ FVL -> нужно 4 ---
    fvl_signal = False
    if liq:
        fvl_signal = wick and false_break and ifvg_5 and choch_5

    signal = zone_signal or fvl_signal
    scenario = "ЗОНА" if zone_signal else ("FVL / Ликвидность" if fvl_signal else "-")

    # Направление по CHoCH в 5М
    is_long = float(df_5m['Close'].iloc[-1]) > float(df_5m['High'].iloc[-20:-1].max()) if len(df_5m) > 20 else True
    direction = "🟢 LONG" if is_long else "🔴 SHORT"
    tp = price + 20 if is_long else price - 20

    text = (
        f"📊 GOLD: {price:.1f}\n\n"
        f"1H -> 5M | 4H -> 15M\n"
        f"Зона: {zone['type'] if zone else 'нет'} {f'{zone['low']:.1f}-{zone['high']:.1f}' if zone else ''}\n"
        f"Ликвидность: {liq if liq else 'нет'}\n\n"
        f"--- ЗОНА ИНТЕРЕСА (нужно 2) ---\n"
        f"CHoCH (слом): {'✅' if choch_5 else 'нет'}\n"
        f"iFVG: {'✅' if ifvg_5 else 'нет'}\n"
        f"{'✅ 2 подтверждения - можно вход' if zone and choch_5 and ifvg_5 else 'ЖДИ - нет 2-х подтверждений'}\n\n"
        f"--- FVL / ЛИКВИДНОСТЬ (нужно 4) ---\n"
        f"Фитиль: {'✅' if wick else 'нет'}\n"
        f"Ложный пробой: {'✅' if false_break else 'нет'}\n"
        f"iFVG: {'✅' if ifvg_5 else 'нет'}\n"
        f"CHoCH (слом): {'✅' if choch_5 else 'нет'}\n"
        f"{'✅ 4 подтверждения - FVL собран' if fvl_signal else 'ЖДИ - FVL не собран'}\n\n"
        f"🏦 Вход: 5M\n"
        f"Сценарий: {scenario}\n"
        f"Направление: {direction if signal else '-'}\n"
        f"Сигнал: {'✅ СИГНАЛ' if signal else 'нет - ЖДИ'}\n"
        f"ТР: {tp:.1f} {'(только если сигнал)' if signal else ''}"
    )
    return {"text": text, "signal": signal}

# ========== ТЕЛЕГРАМ: АВТО + КНОПКА ==========
async def check_auto(context: ContextTypes.DEFAULT_TYPE):
    res = analyze()
    if res and res["signal"]:
        await context.bot.send_message(chat_id=CHAT_ID, text=res["text"])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    kb = ReplyKeyboardMarkup([["/gold"]], resize_keyboard=True)
    await update.message.reply_text("Сигнальщик запущен. Смотрю каждую минуту. /gold - проверить самому.", reply_markup=kb)

async def gold_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    res = analyze()
    if not res:
        await update.message.reply_text("Нет данных, попробуй через минуту")
        return
    await update.message.reply_text(res["text"])
def main():
    keep_alive()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("gold", gold_cmd))
    # Авто: каждую минуту, шлет только если все условия совпали
    app.job_queue.run_repeating(check_auto, interval=60, first=10)
    asyncio.set_event_loop(asyncio.new_event_loop())
    app.run_polling()

if __name__ == "__main__":
    main()
