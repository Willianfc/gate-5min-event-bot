# Bot Gate "5 Min Up or Down" — Plano de Implementação

Bot em Python que (1) coleta dados de todas as janelas de 5 min e (2) entra automaticamente quando a estratégia de fim de janela é atendida.

## 1. Estratégia (regra de entrada)

Comprar o lado vencedor **somente se TODOS** os filtros forem verdadeiros:

| Filtro | Parâmetro `.env` | Default |
|---|---|---|
| Tempo restante na janela | `MAX_SECONDS_LEFT` | 75 s |
| Tempo mínimo (evita book fechado) | `MIN_SECONDS_LEFT` | 15 s |
| Distância \|spot − strike\| / strike | `MIN_DISTANCE_PCT` | 0.03 (%) |
| TWAP parcial da janela do mesmo lado que o spot | fixo | obrigatório |
| Preço do share do lado vencedor (melhor ask) | `MAX_SHARE_PRICE` | 0.78 |
| Momentum contrário: spot não se aproximou do strike mais que X% nos últimos 15 s | `MAX_REVERSAL_PCT` | 0.015 (%) |
| Liquidez no ask até o preço limite ≥ stake | fixo | obrigatório |

Execução: ordem **limit** ao preço `min(best_ask, MAX_SHARE_PRICE)`, stake fixo `STAKE_USDT`. Máx. 1 entrada por janela por ativo. Nunca martingale.

Risco: parar o dia se `perda_dia >= DAILY_LOSS_LIMIT_USDT` ou `entradas_dia >= MAX_TRADES_PER_DAY`.

## 2. Estrutura de arquivos

```
bot5minutos/
├── .env.example
├── requirements.txt
├── config.py          # carrega .env (python-dotenv), dataclass Settings
├── gate_client.py     # REST + WebSocket Gate (auth HMAC-SHA512, odds, book, ordens)
├── spot_feed.py       # WS preço spot/futuros (Gate; fallback Binance) por ativo
├── collector.py       # grava snapshot/s em SQLite: odds, book, spot, strike, twap_parcial
├── strategy.py        # função pura: should_enter(snapshot) -> Signal|None
├── executor.py        # envia ordem, confirma fill, registra trade
├── risk.py            # limites diários, kill switch
├── main.py            # loop asyncio: por ativo, a cada 1 s -> snapshot -> strategy -> executor
├── backtest.py        # roda strategy.py sobre o SQLite coletado, imprime winrate/EV por faixa
└── data/bot.sqlite
```

## 3. `.env.example`

```
GATE_API_KEY=
GATE_API_SECRET=
MODE=paper              # paper | live
ASSETS=BNB,BTC,ETH,SOL  # mercados "<ASSET> 5 Min Up or Down" (TWAP)
STAKE_USDT=5
MAX_SECONDS_LEFT=75
MIN_SECONDS_LEFT=15
MIN_DISTANCE_PCT=0.03
MAX_SHARE_PRICE=0.78
MAX_REVERSAL_PCT=0.015
DAILY_LOSS_LIMIT_USDT=30
MAX_TRADES_PER_DAY=40
DB_PATH=data/bot.sqlite
LOG_LEVEL=INFO
```

## 4. Dados a persistir (SQLite)

**snapshots** (1 linha/segundo/ativo): `ts, asset, event_id, window_start, window_end, strike, spot, twap_partial, seconds_left, up_bid, up_ask, down_bid, down_ask, down_ask_qty, up_ask_qty`

**windows** (1 linha/janela): `event_id, asset, strike, result (UP|DOWN), settled_price, settled_at`

**trades**: `ts, event_id, asset, side, price, qty, stake, mode, fill_status, result, pnl`

## 5. Fluxo do `main.py`

1. Carregar Settings; abrir SQLite; conectar WS spot + WS eventos para cada ativo.
2. Descobrir evento ativo da janela corrente (REST: listar eventos `*-updown-5m` abertos; url do evento no site: `gate.com/pt-br/trade-events/bnb-updown-5m?eventId=...`).
3. Loop 1 s: montar snapshot → `collector.save()` → se `risk.allowed()` e `strategy.should_enter()` → `executor.place()`.
4. Ao fechar janela: buscar resultado, gravar em `windows`, atualizar `trades.pnl`.
5. `MODE=paper`: não envia ordem, registra fill simulado ao best_ask.

## 6. Pontos a investigar na implementação (API Gate)

- Endpoints exatos do produto "Eventos/5 Min Up or Down" — verificar na doc da API v4 (`https://www.gate.com/docs/developers/apiv4/`) ou capturar via DevTools (aba Network) os requests do site: lista de eventos, order book por `eventId`+`outcome`, criar ordem, resultado da janela.
- Fonte oficial do TWAP de liquidação (usar a mesma do contrato; se não exposta, calcular TWAP do spot da própria janela).
- Autenticação: header `KEY`, `Timestamp`, `SIGN` = HMAC-SHA512(secret, `method\npath\nquery\nsha512(body)\ntimestamp`).

## 7. Ordem de desenvolvimento

1. `config.py`, `.env.example`, `requirements.txt` (`aiohttp`, `websockets`, `python-dotenv`).
2. `spot_feed.py` + `gate_client.py` (somente leitura) + `collector.py` → rodar 24–48 h coletando.
3. `backtest.py` → calibrar `MIN_DISTANCE_PCT`, `MAX_SHARE_PRICE`, `MAX_SECONDS_LEFT` por winrate real.
4. `strategy.py`, `risk.py`, `executor.py` em `MODE=paper` por 1–2 dias.
5. `MODE=live` com `STAKE_USDT` mínimo.

## 8. Critérios de aceite

- Coletor roda ≥ 24 h sem cair (reconexão automática de WS).
- Backtest imprime, por faixa de preço de share, `n, winrate, EV` — entrar em live só se EV > 0 após taxas.
- Nenhuma ordem live sem `MODE=live` explícito; kill switch funcional.
- Nunca logar `GATE_API_SECRET`.
