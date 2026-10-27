"""Save your Alpha Vantage API key into .env (for TradingAgents + OpenBB forex/commodities).

Run it, paste your key, press Enter:
    .\\venv\\Scripts\\python.exe set_alpha.py

Get a free key at https://www.alphavantage.co/support/#api-key
"""
import re
import pathlib

ENV = pathlib.Path(__file__).parent / ".env"

print("=" * 60)
print(" Paste your Alpha Vantage API key, then press Enter.")
print("=" * 60)
key = input("Key> ").strip()
if not key:
    print("No key entered. Nothing changed.")
    raise SystemExit(1)

if not ENV.exists():
    print(f"Could not find {ENV}")
    raise SystemExit(1)

text = ENV.read_text(encoding="utf-8")
new, n = re.subn(r"(?m)^ALPHA_VANTAGE_API_KEY=.*$", f"ALPHA_VANTAGE_API_KEY={key}", text)
if n == 0:
    new = text.rstrip() + f"\nALPHA_VANTAGE_API_KEY={key}\n"
ENV.write_text(new, encoding="utf-8")

print(f"\n[OK] Saved ALPHA_VANTAGE_API_KEY to {ENV.name} (length {len(key)}).")
print("Restart the dashboard to pick it up. You can delete this helper: del set_alpha.py")
