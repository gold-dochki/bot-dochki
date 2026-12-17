import os
from flask import Flask
import threading

app = Flask(__name__)

@app.route('/')
def home():
    return "Bot is alive!"

def run_web():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

threading.Thread(target=run_web, daemon=True).start()
import os
import asyncio
import yfinance as yf
import pandas as pd
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

TOKEN = "9240587538:AAFTWV23fU2w7R5XCwa5nGiNZFn3GrDoGCA"
TICKER = "GC=F"

def get_df(interval, period):
    try:
        df = yf.download(TICKER, interval=interval, period=period, progress=False, auto_adjust=False)
        if df.empty: return None
        df.columns = df.columns.get_level_values(0) if hasattr(df.columns, 'get_level_values') else df.columns
        return df
    except Exception as e:
        print("get_df err", e); return None

def last(df, col):
    return float(df[col].to_numpy()[-1])

# --- Подтверждения на LTF (5M / 15M) ---
def has_wick(df):
    # длинный фитиль у последней/предпоследней свечи
    for i in [-1, -2]:
        o,h,l,c = [float(df[x].to_numpy()[i]) for x in ['Open','High','Low','Close']]
        body = abs(c-o); up = h-max(o,c); dn = min(o,c)-l
        if up > body*1.5 or dn > body*1.5: return True
    return False

def has_false_breakout(df, level, is_high):
    # цена проколола уровень и вернулась обратно
    highs = df['High'].to_numpy(); lows = df['Low'].to_numpy(); closes = df['Close'].to_numpy()
    if is_high:
        return highs[-2] > level and closes[-1] < level
    else:
        return lows[-2] < level and closes[-1] > level

def has_ifvg(df):
    # iFVG упрощенно: имбаланс, который цена уже перекрыла
    # берем последние 10 свечей, ищем гэп и его перекрытие
    for i in range(-10, -2):
        try:
            h1 = float(df['High'].to_numpy()[i]); l3 = float(df['Low'].to_numpy()[i+2])
            h3 = float(df['High'].to_numpy()[i+2]); l1 = float(df['Low'].to_numpy()[i])
            # бычий FVG: low[i+2] > high[i]
            if l3 > h1:
                # цена вернулась внутрь гэпа
                if float(df['Low'].to_numpy()[-1]) < l3: return True
            if h3 < l1:
                if float(df['High'].to_numpy()[-1]) > h3: return True
        except: pass
    return False

def has_choch(df, direction):
    # CHOCH: слом против прошлого движения
    # direction 'long' = слом вверх после падения, 'short' = слом вниз после роста
    closes = df['Close'].to_numpy()
    if len(closes) < 10: return False
    if direction == 'long':
        return closes[-1] > max(closes[-10:-2]) and closes[-5] < closes[-10]
    else:
        return closes[-1] < min(closes[-10:-2]) and closes[-5] > closes[-10]

def check_one(htf_interval, ltf_interval, htf_name):
    df_htf = get_df(htf_interval, "1mo" if htf_interval=="4h" else "10d")
    df_ltf = get_df(ltf_interval, "5d" if ltf_interval=="5m" else "10d")
    if df_htf is None or df_ltf is None: return None
    price = last(df_ltf, 'Close')
    # Зоны HTF: последний имбаланс / ордер-блок = min/max последних 20 свечей HTF
    hi = float(df_htf['High'].to_numpy()[-20:].max()); lo = float(df_htf['Low'].to_numpy()[-20:].min())
    # Ликвидность HTF: максимум/минимум HTF + FVL (FVG на HTF)
    liq_high = float(df_htf['High'].to_numpy().max()); liq_low = float(df_htf['Low'].to_numpy().min())

    # 1. ЗОНА
    near_zone = abs(price-lo)/price < 0.002 or abs(price-hi)/price < 0.002
    if near_zone:
        is_long = abs(price-lo) < abs(price-hi)
        direction = 'long' if is_long else 'short'
        c1 = has_ifvg(df_ltf); c2 = has_choch(df_ltf, direction)
        if c1 and c2:
            return f"🟢 СИГНАЛ {htf_name} ЗОНА\nGOLD: {price:.1f}\nЗона: {'OB/Имбаланс низ' if is_long else 'OB/Имбаланс верх'}\nПодтверждения: iFVG ✅ + CHOCH ✅\nВход на {ltf_interval}, SL за зону, TP 1:2"
        return f"⏳ {htf_name} ЗОНА: цена у зоны {price:.1f}, ждем iFVG + CHOCH. iFVG={'✅' if c1 else '❌'} CHOCH={'✅' if c2 else '❌'}"

    # 2. ЛИКВИДНОСТЬ (вкл FVL)
    near_liq = abs(price-liq_high)/price < 0.002 or abs(price-liq_low)/price < 0.002
    if near_liq:
        is_high = abs(price-liq_high) < abs(price-liq_low)
        level = liq_high if is_high else liq_low
        direction = 'short' if is_high else 'long'  # от ликвидности разворот
        w = has_wick(df_ltf); fb = has_false_breakout(df_ltf, level, is_high)
        iv = has_ifvg(df_ltf); ch = has_choch(df_ltf, direction)
        if w and fb and iv and ch:
            return f"🟢 СИГНАЛ {htf_name} ЛИКВИДНОСТЬ / FVL\nGOLD: {price:.1f}\nЛиквидность: {'сверху' if is_high else 'снизу'}\nПодтверждения: фитиль ✅ + ложный пробой ✅ + iFVG ✅ + CHOCH ✅\nВход на {ltf_interval}, SL за прокол, TP 1:2"
        return f"⏳ {htf_name} ЛИКВИДНОСТЬ: цена у ликвидности {price:.1f}, ждем 4 подтв. Фитиль={'✅' if w else '❌'} ЛП={'✅' if fb else '❌'} iFVG={'✅' if iv else '❌'} CHOCH={'✅' if ch else '❌'}"
    return None

async def check_all(update=None, context=None):
    msgs = []
    for htf, ltf in [("1h","5m"), ("4h","15m")]:
        r = check_one(htf, ltf, htf.upper())
        if r: msgs.append(r)
    text = "\n\n".join(msgs) if msgs else "Сейчас цена далеко от зон и ликвидности. Ждем."
    if update: await update.message.reply_text(text)
    return text

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Сигнальщик 2 запущен.\n1H->5M, 4H->15M\nЗона: iFVG+CHOCH\nЛиквидность/FVL: фитиль+ЛП+iFVG+CHOCH\n/check - проверить сейчас")

async def cmd_check(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Проверяю...")
    await check_all(update, context)

async def auto(context: ContextTypes.DEFAULT_TYPE):
    text = await check_all()
    if text and "СИГНАЛ" in text:
        await context.bot.send_message(chat_id=context.job.chat_id, text=text)

def main():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)  
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("check", cmd_check))
    # авто - сюда надо вписать chat_id, после первого /start посмотри в логах
    # app.job_queue.run_repeating(auto, interval=60, first=10)
    app.run_polling()

if __name__ == "__main__":
    (main())
