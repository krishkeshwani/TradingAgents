"""One-time helper: safely write your Google Gemini API key into .env.

Run it, paste your key when asked, press Enter. That's it.
    .\\venv\\Scripts\\python.exe add_key.py
"""
import re
import pathlib

env_path = pathlib.Path(__file__).parent / ".env"

print("=" * 60)
print(" Paste your Google Gemini API key below, then press Enter.")
print(" (Right-click in the terminal to paste. It's normal that")
print("  the key may not appear as you paste — just press Enter.)")
print("=" * 60)
key = input("Key> ").strip()

if not key:
    print("\nNo key entered. Nothing was changed.")
    raise SystemExit(1)

if not env_path.exists():
    print(f"\nCould not find .env at {env_path}")
    raise SystemExit(1)

text = env_path.read_text(encoding="utf-8")
new_text, count = re.subn(
    r"(?m)^GOOGLE_API_KEY=.*$", f"GOOGLE_API_KEY={key}", text
)
if count == 0:
    new_text = text.rstrip() + f"\nGOOGLE_API_KEY={key}\n"

env_path.write_text(new_text, encoding="utf-8")

print(f"\n[OK] Saved! Your key is now in {env_path.name} (length {len(key)} chars).")
print("You can delete this helper file now if you like: del add_key.py")
print("Next: run  .\\venv\\Scripts\\python.exe main.py")
