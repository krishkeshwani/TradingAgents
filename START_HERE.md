# 👋 START HERE — TradingAgents is installed & ready

Set up by Claude while you were asleep. Everything that can be done without your
personal API keys **is done and verified**. This file tells you the *one* thing
left to do, how to run it, how it works, and what it costs.

---

## ✅ What's already done

| Step | Status |
|------|--------|
| Repo cloned to `C:\Users\krish\TradingAgents` | ✅ Done |
| Python 3.12.10 virtual environment (`venv/`) | ✅ Created |
| All dependencies installed (LangGraph, LLM SDKs, yfinance, etc.) | ✅ Done |
| Dev tools + full test suite | ✅ **576 tests passed**, 2 skipped (optional) |
| Package import + `tradingagents` CLI command | ✅ Verified working |
| Live market data layer (Yahoo Finance, no key) | ✅ Verified (pulled real AAPL data) |
| `.env` config file created from template | ✅ Created (needs your key — see below) |

---

## 🔑 The ONE thing left for you: add an API key

I **cannot** enter API keys for you (hard safety rule, and I don't have them).
This is the only manual step, and it takes ~2 minutes.

**Why a key is needed:** the *market data* is free (Yahoo Finance). But the
"agents" are Large Language Models — you need an account with **one** LLM
provider so the agents can think. Pick **one** of the paths below.

### Path A — Use a cloud LLM provider (easiest, costs a little money)

1. Get an API key from **one** provider:
   - **OpenAI** (this is the project's default): https://platform.openai.com/api-keys
   - **Anthropic / Claude**: https://console.anthropic.com/settings/keys
   - **Google Gemini** (has a free tier): https://aistudio.google.com/app/apikey
   - Others supported: xAI Grok, DeepSeek, Qwen, GLM, MiniMax, OpenRouter, Groq, Mistral, NVIDIA

2. Open `C:\Users\krish\TradingAgents\.env` in Notepad and paste your key next
   to the matching line. Examples:

   ```env
   # If you chose OpenAI (this is the default — nothing else to change):
   OPENAI_API_KEY=sk-your-key-here

   # If you chose Anthropic/Claude, ALSO set the provider + models near the
   # bottom of the file (uncomment these lines):
   ANTHROPIC_API_KEY=sk-ant-your-key-here
   TRADINGAGENTS_LLM_PROVIDER=anthropic
   TRADINGAGENTS_DEEP_THINK_LLM=claude-sonnet-5
   TRADINGAGENTS_QUICK_THINK_LLM=claude-haiku-4-5

   # If you chose Google Gemini (cheapest / has free tier):
   GOOGLE_API_KEY=your-key-here
   TRADINGAGENTS_LLM_PROVIDER=google
   TRADINGAGENTS_DEEP_THINK_LLM=gemini-3.5-flash
   TRADINGAGENTS_QUICK_THINK_LLM=gemini-3.5-flash
   ```

3. Save the file. **Done.** Jump to ▶️ *How to run* below.

### Path B — 100% free, no API key, fully local (optional, heavier)

Run the LLMs on your own machine with **Ollama** — no cloud, no cost, no key.
Trade-off: needs a multi-GB model download and is slower / lower quality.

1. Install Ollama from https://ollama.com/download
2. In a terminal: `ollama pull qwen3` (downloads the model)
3. In `.env`, uncomment/set:
   ```env
   TRADINGAGENTS_LLM_PROVIDER=ollama
   TRADINGAGENTS_DEEP_THINK_LLM=qwen3:latest
   TRADINGAGENTS_QUICK_THINK_LLM=qwen3:latest
   ```

> I did **not** install Ollama for you — it's a separate several-GB download and
> a system-level install I didn't want to do unattended. Do this only if you
> want the free route.

---

## ▶️ How to run

Open **PowerShell** and go to the project folder:

```powershell
cd C:\Users\krish\TradingAgents
```

### Option 1 — Interactive CLI (recommended first run)

```powershell
.\venv\Scripts\tradingagents.exe
```

A menu walks you through: **ticker** (e.g. `AAPL`, `NVDA`, `BTC-USD`), **date**,
**LLM provider**, **research depth**, etc. It then shows each agent's report live
as it works, ending with a BUY / HOLD / SELL decision.

> If PowerShell complains about running scripts, use the full `.exe` path exactly
> as above — it sidesteps the execution-policy prompt. (Activating with
> `.\venv\Scripts\Activate.ps1` also works if your policy allows it.)

### Option 2 — Quick one-shot test (non-interactive)

Runs a single hard-coded analysis (NVDA) using whatever provider/keys are in
`.env`. Good for confirming your key works:

```powershell
.\venv\Scripts\python.exe main.py
```

### Cheap first-run tip 💡

Your **first** run should use the *cheapest* models to confirm the whole
pipeline works before spending real money. In `.env` set both models to a small
one, e.g. OpenAI:
```env
TRADINGAGENTS_DEEP_THINK_LLM=gpt-5.4-mini
TRADINGAGENTS_QUICK_THINK_LLM=gpt-5.4-mini
TRADINGAGENTS_MAX_DEBATE_ROUNDS=1
```

---

## 💸 Cost & safety — read this

- This is a **research / simulation** tool. It does **NOT** connect to a broker,
  does **NOT** place real trades, and does **NOT** touch real money. Its output
  is a *simulated* recommendation for study only — **not financial advice.**
- A single analysis makes **many** LLM calls (4 analysts + a bull/bear debate +
  trader + a 3-way risk debate + portfolio manager). With frontier models
  (gpt-5.5, claude-opus) one run can cost **a few dollars**; with mini/flash
  models it's **cents**. Start cheap.
- Your API keys live only in the local `.env` file. `.gitignore` already excludes
  `.env`, so keys won't get committed if you push to GitHub. Never share `.env`.

---

## 🧠 How it works (the architecture)

TradingAgents simulates a trading firm as a pipeline of specialized LLM agents,
orchestrated with **LangGraph**. For a given ticker + date:

```
                    ┌─────────────────── ANALYST TEAM ───────────────────┐
   Ticker + Date →  │ Fundamentals · Sentiment · News · Technical         │
                    └───────────────────────┬─────────────────────────────┘
                                             ▼
                    ┌──────────── RESEARCH TEAM (debate) ─────────────────┐
                    │ Bull researcher  ⇄  Bear researcher  → Research Mgr  │
                    └───────────────────────┬─────────────────────────────┘
                                             ▼
                                      ┌────────────┐
                                      │   TRADER   │  proposes a trade
                                      └─────┬──────┘
                                            ▼
                    ┌──────────── RISK TEAM (debate) ─────────────────────┐
                    │ Aggressive ⇄ Conservative ⇄ Neutral → Portfolio Mgr │
                    └───────────────────────┬─────────────────────────────┘
                                             ▼
                             FINAL DECISION:  BUY / HOLD / SELL
```

1. **Analyst Team** — four analysts each write a report:
   - *Fundamentals* (financials, valuation), *Sentiment* (news headlines,
     StockTwits, Reddit), *News* (macro/global events), *Technical* (MACD, RSI…).
2. **Research Team** — a **bull** and a **bear** researcher debate the analysts'
   findings; a Research Manager synthesizes the winning case.
3. **Trader** — turns the research into a concrete proposed trade.
4. **Risk Team** — aggressive, conservative, and neutral risk voices debate it;
   the **Portfolio Manager** gives the final BUY/HOLD/SELL call.
5. **Memory / reflection** — the decision is logged to
   `~/.tradingagents/memory/trading_memory.md`. On a later run of the same
   ticker, it looks up the *realized* return and feeds that lesson back in, so
   the system "learns" across runs.

**Data sources (all default to free, keyless Yahoo Finance):** prices, technical
indicators, fundamentals, and news. Optional upgrades: Alpha Vantage
(`ALPHA_VANTAGE_API_KEY`), FRED macro data (`FRED_API_KEY`, free) — see `.env`.

**Where results go:** logs and reports are saved under
`C:\Users\krish\.tradingagents\logs\`.

---

## 🛠️ Troubleshooting

| Symptom | Fix |
|---------|-----|
| `AuthenticationError` / 401 | Key missing or wrong in `.env`; check you set the key for the provider you selected. |
| `RateLimitError` / 429 | You're calling too fast or out of quota/credits. Add credit, or set `TRADINGAGENTS_LLM_MAX_RETRIES=6` in `.env`. |
| "Model ... is not in the known model list" | Just a warning — it still runs. Ignore, or pick a listed model. |
| PowerShell won't run the activate script | Use the full path `.\venv\Scripts\tradingagents.exe` (shown above) instead of activating. |
| Provider mismatch (key set but wrong provider) | Make sure `TRADINGAGENTS_LLM_PROVIDER` in `.env` matches the key you added. |
| Want to re-verify the install | `.\venv\Scripts\python.exe -m pytest -q` |

---

## 📚 Reference

- Full project README: [`README.md`](README.md)
- All config options: [`tradingagents/default_config.py`](tradingagents/default_config.py)
- Every environment variable, annotated: [`.env`](.env) (your live config) and `.env.example`
- Version history: [`CHANGELOG.md`](CHANGELOG.md)
- Paper: https://arxiv.org/abs/2412.20138

---

### TL;DR
1. Put an API key in `.env` (OpenAI is default; 2 min — see 🔑 above).
2. `cd C:\Users\krish\TradingAgents`
3. `.\venv\Scripts\tradingagents.exe`
4. Pick a ticker, watch the agents debate, get a BUY/HOLD/SELL. Start with cheap models.

*Not financial advice. Research/simulation only — no real trades are placed.*
