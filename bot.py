import os
import logging
import yfinance as yf
import pandas as pd
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, CallbackQueryHandler, ContextTypes
from flask import Flask
import threading

TOKEN = os.getenv("BOT_TOKEN", "8414104227:AAF2mY5eM4K1e4P8o0dG1K4gB6lDkLrR_2c")
app_flask = Flask(__name__)

@app_flask.route('/')
def home():
    return "Bot Gold is alive!"

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app_flask.run(host="0.0.0.0", port=port)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_candles(timeframe):
    try:
        ticker = yf.Ticker("GC=F")
        df = ticker.history(period="5d", interval=timeframe)
        if df.empty:
            return None
        return df
    except Exception as e:
        logger.error(f"Ошибка yfinance {timeframe}: {e}")
        return None

def find_zone(df):
    if df is None or len(df) < 5:
        return "Нет данных", 0, 0
    last = df.iloc[-1]
    prev = df.iloc[-2]
    price = float(last['Close'])
    # Простая логика: смотрим последние свечи
    # Imbalance: большая свеча
    body = abs(float(last['Close']) - float(last['Open']))
    avg_body = 0
    for i in range(max(0, len(df)-10), len(df)):
        avg_body += abs(float(df.iloc[i]['Close']) - float(df.iloc[i]['Open']))
    avg_body = avg_body / 10 if avg_body else 1
    if body > avg_body * 1.5:
        if float(last['Close']) > float(last['Open']):
            zone = "Imbalance вверх"
        else:
            zone = "Imbalance вниз"
    else:
        # FVG / Order Block - упрощенно по последней структуре
        if price > float(prev['High']):
            zone = "Пробой вверх - ждем ретест"
        elif price < float(prev['Low']):
            zone = "Пробой вниз - ждем ретест"
        else:
            zone = "Консолидация - ждем пробой"
    high = float(last['High'])
    low = float(last['Low'])
    return zone, high, low

def analyze_gold():
    df_1h = get_candles("1h")
    df_5m = get_candles("5m")
    df_4h = get_candles("4h")
    df_15m = get_candles("15m")
    if df_1h is None:
        return "⚠️ Нет данных по золоту, попробуй чуть позже."
    price = float(df_1h.iloc[-1]['Close'])
    zone_1h, h1, l1 = find_zone(df_1h)
    zone_5m, h5, l5 = find_zone(df_5m)
    zone_4h, h4, l4 = find_zone(df_4h)
    zone_15m, h15, l15 = find_zone(df_15m)
    text = f"""👑 <b>ЗОЛОТО - АНАЛИЗ</b>
💰 Цена: <b>{price:.1f}</b>

<b>🔗 Связка 1: 1H → 5M</b>
1H: {zone_1h}
5M: {zone_5m}

<b>🔗 Связка 2: 4H → 15M</b>
4H: {zone_4h}
15M: {zone_15m}

<i>Связка = старший таймфрейм дает направление, младший - точку входа.</i>
"""
    return text

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[InlineKeyboardButton("👑 ПРОВЕРИТЬ ЗОЛОТО", callback_data="check_gold")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "👋 Привет! Я бот для анализа Золота.\n\nНажми кнопку ниже, чтобы получить свежий анализ.",
        reply_markup=reply_markup
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "check_gold":
        await query.edit_message_text("⏳ Анализирую золото...")
        text = analyze_gold()
        keyboard = [[InlineKeyboardButton("🔄 ПРОВЕРИТЬ ЕЩЁ РАЗ", callback_data="check_gold")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=reply_markup)

def main():
    threading.Thread(target=run_flask, daemon=True).start()
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    print("Бот Золото запущен - только золото!")
    app.run_polling()

if __name__ == "__main__":
    main()
