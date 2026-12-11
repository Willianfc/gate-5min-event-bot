# Gate.io 5-Minute Event Trading Bot

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-williandev-blue)](https://ko-fi.com/williandev)

Automated trading bot for Gate.io's **5-minute Up/Down crypto event markets**
(BNB, BTC, ETH, SOL). Collects live orderbook data, applies a distance/price
strategy near each event's close, and executes in **paper** or **live** mode
with hybrid maker/taker order placement.

## Features

- **Event-cycle trading** — polls each 5-min event window (1s inside the
  entry zone, 5s idle), reads strike vs. current price from the official
  Gate feed and effective Up/Down asks from the orderbook
- **Strategy filters** — min/max seconds left, minimum distance %, max share
  price, max reversal %; risk limits per trade, per day and max trades/day
- **Hybrid execution** — posts maker orders first (0% fee), falls back to
  taker near the deadline; configurable via `EXEC_MODE`
- **Paper mode** — full dry-run with local SQLite logging for safe tuning
- **Backtest** — `backtest.py` / `backtest_mm.py` replay collected snapshots
- **Market maker module** (`mm.py`) and daily-loss kill switch
- **Telegram notifications** for entries, exits and daily PnL

## Stack

Python 3.10+, `curl_cffi` (HTTP), `python-dotenv`, SQLite — no frameworks,
single-process asyncio.

## Quickstart

```powershell
cd bot5minutos
python -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # fill in your keys
python main.py
```

Start with `MODE=paper` until you're confident in the strategy numbers.

## Configuration

Copy `.env.example` to `.env` (never commit `.env`):

| Variable | Where to get it |
|---|---|
| `GATE_API_KEY` / `GATE_API_SECRET` | Gate.io → API Management (trade scope only — **never enable withdrawals**) |
| `TELEGRAM_BOT_TOKEN` | Create a bot with @BotFather on Telegram |
| `TELEGRAM_CHAT_ID` | Your chat ID via @userinfobot |
| `EVENT_COOKIE` / `EVENT_DEVICE_TOKEN` | Required for `MODE=live` — copy from DevTools → Network on a real order |
| `MODE` | `paper` (default, safe) or `live` |
| `STAKE_USDT`, `DAILY_LOSS_LIMIT_USDT`, `MAX_TRADES_PER_DAY` | Risk budget |
| `MIN_DISTANCE_PCT`, `MAX_SHARE_PRICE`, `MAX_REVERSAL_PCT` | Entry filters |
| `EXEC_MODE` | `maker`, `taker` or `hybrid` |

## Project structure

```
bot5minutos/
├── main.py            # event loop (poll → snapshot → strategy → execute)
├── collector.py       # event/detail/orderbook polling
├── gate_client.py     # Gate.io event market API client
├── strategy.py        # entry rules (distance, price, time)
├── executor.py        # order placement (maker/taker/hybrid)
├── mm.py              # market-maker order logic
├── risk.py            # limits & kill switch
├── backtest.py        # replay trades on collected data
├── notifier.py        # Telegram alerts
└── data/              # SQLite + snapshots (gitignored)
```

## Known limitations

- `MODE=live` requires a valid `EVENT_COOKIE` — it expires and must be
  refreshed manually from a browser session
- Event contracts are binary; strategy edge depends entirely on entry
  filters and fee tier
- Single-exchange — no cross-exchange hedging

## ⚠️ Risk disclaimer

Trading crypto carries real risk of loss. This bot is provided as-is for
educational purposes. Always start in `MODE=paper` and only risk capital
you can afford to lose.

---

## ☕ Support this project

This project is open-source and free. If it helped you, consider supporting —
it keeps development going and new bots coming.

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/williandev)

**Crypto donations**

| Coin | Address |
|-------|----------|
| Solana (SOL) | `G72iZdL88jHPgU3N2nPACVea9vrXJnMPBEwFp7MKg1S3` |
| Ethereum (ETH) | `0x9B61b863a3B88feCb98F7530e6Caf7D620a35E6f` |
| Bitcoin (BTC) | `bc1qc7ds7jtypuc9tu09x8txvx5pfxaap8qtae7at7` |

**Contact:** willianfcamara.dev@gmail.com

---

---

# Bot de Trading — Eventos de 5 Minutos na Gate.io

Bot automatizado para os **mercados de eventos Up/Down de 5 minutos** da
Gate.io (BNB, BTC, ETH, SOL). Coleta o orderbook ao vivo, aplica uma
estratégia de distância/preço perto do fechamento de cada evento e executa
em modo **paper** ou **live** com ordens híbridas maker/taker.

## Features

- **Trading por ciclo de evento** — cada janela de 5 min (poll de 1s na zona
  de entrada, 5s em idle); lê strike vs. preço atual da fonte oficial e
  asks efetivas Up/Down do book
- **Filtros de estratégia** — segundos min/máx restantes, distância mínima %,
  preço máx por share, reversão máx %; limites de risco por trade, por dia
  e máx de trades/dia
- **Execução híbrida** — posta maker primeiro (0% fee), cai para taker perto
  do deadline; configurável via `EXEC_MODE`
- **Modo paper** — simulação completa com log em SQLite local
- **Backtest** — `backtest.py` / `backtest_mm.py` replay dos snapshots
- **Módulo market maker** (`mm.py`) e kill switch de perda diária
- **Notificações Telegram** para entradas, saídas e PnL diário

## Stack

Python 3.10+, `curl_cffi` (HTTP), `python-dotenv`, SQLite — sem frameworks,
asyncio em processo único.

## Como rodar

```powershell
cd bot5minutos
python -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # preencha suas chaves
python main.py
```

Comece com `MODE=paper` até confiar nos números da estratégia.

## Configuração

Copie `.env.example` para `.env` (nunca commite `.env`):

| Variável | Onde obter |
|---|---|
| `GATE_API_KEY` / `GATE_API_SECRET` | Gate.io → API Management (só scope trade — **nunca habilite saque**) |
| `TELEGRAM_BOT_TOKEN` | Crie um bot com @BotFather no Telegram |
| `TELEGRAM_CHAT_ID` | Seu chat ID via @userinfobot |
| `EVENT_COOKIE` / `EVENT_DEVICE_TOKEN` | Necessário para `MODE=live` — copie do DevTools → Network de uma ordem real |
| `MODE` | `paper` (padrão, seguro) ou `live` |
| `STAKE_USDT`, `DAILY_LOSS_LIMIT_USDT`, `MAX_TRADES_PER_DAY` | Orçamento de risco |
| `MIN_DISTANCE_PCT`, `MAX_SHARE_PRICE`, `MAX_REVERSAL_PCT` | Filtros de entrada |
| `EXEC_MODE` | `maker`, `taker` ou `hybrid` |

## Estrutura do projeto

```
bot5minutos/
├── main.py            # loop do evento (poll → snapshot → estratégia → execução)
├── collector.py       # polling de evento/detalhe/orderbook
├── gate_client.py     # cliente da API de eventos da Gate.io
├── strategy.py        # regras de entrada (distância, preço, tempo)
├── executor.py        # envio de ordens (maker/taker/hybrid)
├── mm.py              # lógica de market maker
├── risk.py            # limites & kill switch
├── backtest.py        # replay de trades nos dados coletados
├── notifier.py        # alertas Telegram
└── data/              # SQLite + snapshots (gitignored)
```

## Limitações conhecidas

- `MODE=live` exige `EVENT_COOKIE` válido — ele expira e precisa ser
  renovado manualmente da sessão do browser
- Contratos de evento são binários; o edge depende totalmente dos filtros
  de entrada e do seu nível de fee
- Exchange única — sem hedge cross-exchange

## ⚠️ Aviso de risco

Operar cripto tem risco real de perda. Bot fornecido as-is para fins
educacionais. Comece sempre em `MODE=paper` e arrisque apenas o que pode
perder.

## ☕ Apoie o projeto

Este projeto é open-source e gratuito. Se ele te ajudou, considere apoiar —
ajuda a manter o desenvolvimento e novos bots chegando.

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/williandev)

**Doações em cripto**

| Moeda | Endereço |
|-------|----------|
| Solana (SOL) | `G72iZdL88jHPgU3N2nPACVea9vrXJnMPBEwFp7MKg1S3` |
| Ethereum (ETH) | `0x9B61b863a3B88feCb98F7530e6Caf7D620a35E6f` |
| Bitcoin (BTC) | `bc1qc7ds7jtypuc9tu09x8txvx5pfxaap8qtae7at7` |

**Contato:** willianfcamara.dev@gmail.com
