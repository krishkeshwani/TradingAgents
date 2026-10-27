"""Set your Telegram bot token + chat id in BOTH projects at once.

Run it, paste your token (and chat id if you have it):
    .\\venv\\Scripts\\python.exe set_telegram.py

Get a token from @BotFather (/newbot). Get your chat id by messaging your bot
then running the JARVIS bot (its /start reply shows it), or from @userinfobot.
"""
import re
import pathlib

ENV = pathlib.Path(__file__).parent / ".env"
JARVIS_CFG = pathlib.Path(r"C:\Users\krish\J.A.R.V.I.S\config.py")

print("=" * 60)
print(" Paste your Telegram BOT TOKEN (from @BotFather), press Enter.")
print("=" * 60)
token = input("Token> ").strip()
if not token:
    print("No token entered. Nothing changed.")
    raise SystemExit(1)
chat = input("Chat id (optional, press Enter to skip)> ").strip()


def set_env_line(text, key, value):
    pat = rf"(?m)^{re.escape(key)}=.*$"
    if re.search(pat, text):
        return re.sub(pat, f"{key}={value}", text)
    return text.rstrip() + f"\n{key}={value}\n"


def set_py_line(text, key, value):
    pat = rf"(?m)^{re.escape(key)}\s*=.*$"
    line = f'{key} = "{value}"'
    if re.search(pat, text):
        return re.sub(pat, line, text)
    return text.rstrip() + f"\n{line}\n"


# 1) TradingAgents .env
if ENV.exists():
    t = ENV.read_text(encoding="utf-8")
    t = set_env_line(t, "TELEGRAM_BOT_TOKEN", token)
    if chat:
        t = set_env_line(t, "TELEGRAM_CHAT_ID", chat)
    ENV.write_text(t, encoding="utf-8")
    print(f"[OK] Updated {ENV}")
else:
    print(f"[skip] {ENV} not found")

# 2) JARVIS config.py
if JARVIS_CFG.exists():
    c = JARVIS_CFG.read_text(encoding="utf-8")
    c = set_py_line(c, "TELEGRAM_BOT_TOKEN", token)
    c = set_py_line(c, "TELEGRAM_CHAT_ID", chat or "")
    if "TRADINGAGENTS_API" not in c:
        c = c.rstrip() + '\nTRADINGAGENTS_API = "http://localhost:8080"\n'
    JARVIS_CFG.write_text(c, encoding="utf-8")
    print(f"[OK] Updated {JARVIS_CFG}")
else:
    print(f"[skip] {JARVIS_CFG} not found")

print("\nDone. Restart the dashboard to enable alerts, and run the JARVIS bot:")
print(r"  JARVIS:  .venv\Scripts\python.exe jarvis_trading_bot.py")
if not chat:
    print("\nNo chat id yet: start the JARVIS bot, send it /start — it replies")
    print("with your chat id. Then run this again and paste it (for dashboard alerts).")
