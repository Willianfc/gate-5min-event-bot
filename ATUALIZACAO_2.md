# Atualização 2 — Execução maker (taxa 0%) e ajustes de economia

Contexto: `GET /apiw/v2/event-contract/fee/current` retorna `fee_rate=0.07` (taker 7%) e `maker_fee_rate=0` (maker 0%). Taker come boa parte do edge; o bot deve preferir ser **maker** (postar bid) e só cair para taker quando sobrar pouco tempo.

Aplicar na ordem. Não mudar os filtros da estratégia além do descrito.

---

## 1. `.env` / `.env.example` / `config.py`
Adicionar:
```
EXEC_MODE=maker          # maker | taker | hybrid
MAKER_TICKS_ABOVE=1      # bid = best_bid + N ticks (tick=0.01)
MAKER_TIMEOUT_SEC=8      # espera fill; depois cancela
HYBRID_TAKER_MIN_SECS=25 # em hybrid: se seconds_left < isto, vai de taker direto
TAKER_FEE_PCT=7
MAKER_FEE_PCT=0
```
Remover `FEE_PCT` (substituído pelos dois acima). Em `Settings`, expor `exec_mode`, `maker_ticks_above`, `maker_timeout_sec`, `hybrid_taker_min_secs`, `taker_fee_pct`, `maker_fee_pct`.

## 2. `strategy.py` — preço alvo por modo
`Signal` ganha campos `maker_price: float` e `taker_price: float`.
- `taker_price = top.ask` (igual a hoje).
- `maker_price = min(top.bid + MAKER_TICKS_ABOVE*0.01, top.ask - 0.01)`; se `top.bid == 0`, usar `top.ask - 0.01`.
- O filtro `MAX_SHARE_PRICE` passa a ser aplicado sobre o **preço efetivo + taxa**:
  `taker_eff = taker_price * (1 + TAKER_FEE_PCT/100)`, `maker_eff = maker_price`.
  Entrar se `min(taker_eff, maker_eff) <= MAX_SHARE_PRICE` (em `hybrid`/`maker`, basta o maker caber).
- `Signal.price` continua = preço que será usado na ordem (decidido no executor), mas manter os dois campos para log/backtest.

## 3. `executor.py` — fluxo maker/hybrid
```
enter():
  mode = EXEC_MODE
  if mode == "hybrid" and seconds_left < HYBRID_TAKER_MIN_SECS: mode = "taker"
  if mode == "taker": price = taker_price; fee = TAKER_FEE_PCT; (fluxo atual)
  else:
      price = maker_price; fee = MAKER_FEE_PCT
      live:  place_event_order(...); esperar MAKER_TIMEOUT_SEC checando open_orders a cada 1 s
             - sumiu do book -> fill="maker_filled"
             - ainda aberta  -> cancel_by_market; se mode=="hybrid" e seconds_left ainda >= MIN_SECONDS_LEFT,
               refazer como taker (1 vez); senão desistir (return None)
      paper: simular fill se, dentro de MAKER_TIMEOUT_SEC, algum snapshot posterior tiver
             `ask <= maker_price` do lado escolhido (verificar via `collector` consultando snapshots
             com ts > ts_ordem). Implementar como "ordem pendente" em memória:
             `self.pending[(event_id)] = {side, price, qty, ts, deadline}`; `AssetBot.tick()`
             chama `executor.check_pending(event_id, book, seconds_left)` a cada tick.
             Se `deadline` passou sem fill -> `paper_maker_unfilled` (gravar em trades com qty=0 e pnl=0
             para medir taxa de fill no backtest), e em hybrid cair para taker se ainda der tempo.
```
`trades` ganha colunas `exec_mode TEXT` e `fee_pct REAL` (migrar em `collector._migrate`). `settle()` usa `fee_pct` gravado no trade, não o global.

## 4. `collector.py`
- Novas colunas em `trades`: `exec_mode`, `fee_pct`, `fill_ts`.
- Método `paper_fill_possible(event_id, side, price, since_ts) -> bool`: `SELECT 1 FROM snapshots WHERE event_id=? AND ts>? AND (CASE side WHEN 'UP' THEN up_ask ELSE down_ask END) <= ? LIMIT 1`.

## 5. `backtest.py`
- Simular os três modos lado a lado e imprimir tabela comparativa:
  `modo | n sinais | n fills | fill% | winrate | EV líquido/contrato`.
- Fill maker = existe snapshot nos `MAKER_TIMEOUT_SEC` seguintes com `ask <= maker_price`.
- Hybrid = maker; se não preencher e `seconds_left` do snapshot seguinte ≥ `MIN_SECONDS_LEFT`, taker ao `ask` daquele snapshot.
- Taxa por modo: taker 7%, maker 0%.

## 6. `gate_client.py` — validar liquidação oficial
`final_price()` nunca retornou `data` em teste (evento 1194369 respondeu `{"code":0}` sem `data`). Fazer:
- Testar o endpoint 10 s, 30 s e 60 s após `closed=True` em um evento real e logar a resposta crua (DEBUG).
- Se continuar vazio, remover `final_price()` e usar `detail.crypto_price` + `winning_outcome_index` como fonte de verdade (já é o resultado oficial).

## 7. `MAX_SHARE_PRICE` — recalibrar
Após 24 h de coleta, rodar `backtest.py` e escolher `MAX_SHARE_PRICE` onde `EV líquido` do modo escolhido ainda é positivo com `n >= 30`. Até lá manter 0.78 **mas** com o filtro de taxa do item 2 (na prática taker passa a exigir ask ≤ 0.73).

---

## Critérios de aceite
- `python -m compileall .` sem erro.
- 10 min em `paper` com `EXEC_MODE=hybrid`: log mostra ordens maker pendentes, fills ou fallback taker; nenhuma exception.
- `trades` registra `exec_mode` e `fee_pct` por trade; `settle()` usa a taxa gravada.
- `backtest.py` imprime a tabela comparativa maker / taker / hybrid.
- `.env.example` atualizado; `FEE_PCT` removido de todos os arquivos.

## Não fazer
- Não alterar `MIN_SECONDS_LEFT`, `MIN_DISTANCE_PCT`, `MAX_REVERSAL_PCT`, nem o filtro `twap_n >= 60`.
- Não ligar `MODE=live` — `place-order` ainda não foi validado com uma ordem real capturada no DevTools.
