# Revisão do bot5minutos — Melhorias a implementar

Estado atual: bot funciona em `MODE=paper`, coleta snapshots reais (validado: 72 snapshots em 35 s, 4 ativos). Abaixo, problemas encontrados e correções, em ordem de prioridade. Aplicar todas; não alterar a lógica da estratégia além do descrito.

---

## P1 — Críticos (afetam corretude / dinheiro)

### 1. `executor.py`: fill paper otimista demais
Hoje o paper assume fill integral ao `best_ask`. Na prática o book é fino perto do fim.
- Em `enter()`, quando `mode=paper`: se `signal.ask_qty < qty`, registrar `fill_status="paper_partial"` e usar `qty = int(signal.ask_qty)`. Se `qty < MIN_CONTRACTS`, não registrar trade (retornar `None` e logar `"liquidez insuficiente"`).
- Adicionar campo `ask_qty: float` ao `Signal` em `strategy.py` (preencher com `top.ask_qty`).

### 2. `gate_client.py`: `place_event_order` nunca foi testado
Body `{eventId, marketId, outcome, price, count}` é inferência do bundle JS.
- Antes de qualquer `MODE=live`, capturar no DevTools (Network → `place-order`) o body real de uma ordem manual e ajustar as chaves.
- Após enviar, consultar `GET /apiw/v2/event-contract/orders?event_id=...` e gravar `fill_status` real (`filled` / `partial` / `open`). Se `open` após 3 s, chamar `POST /apiw/v2/event-contract/orders/cancel-by-market` (body `{event_id, market_id}`) para não deixar ordem pendurada.
- Ler o header `x-gate-device-token` do `.env` (já existe) e **também** enviar os cookies em todas as chamadas (`AsyncSession(headers={"Cookie": ...})`), não só na ordem.

### 3. `main.py`: TWAP parcial inicia vazio
`hist.twap_since()` só tem pontos a partir do momento em que o bot ligou. Se ligar no meio da janela, o TWAP está enviesado e o filtro TWAP passa indevidamente.
- Em `strategy.should_enter()`, exigir `twap_n >= 60` amostras (adicionar parâmetro `twap_n`) — caso contrário retornar `None`.
- `PriceHistory.twap_since()` deve retornar `(media, n)`.

### 4. `risk.py`: `day_stats()` usa UTC bruto e PnL nulo
`SUM(pnl)` ignora trades ainda sem resultado → o kill switch não vê exposição aberta.
- Em `Collector.day_stats()`, retornar também `exposicao_aberta = SUM(stake) WHERE result IS NULL`.
- Em `Risk.refresh()`, bloquear se `-pnl_fechado + exposicao_aberta >= daily_loss_limit_usdt`.

---

## P2 — Robustez operacional

### 5. Rate limit / falhas HTTP
Cada tick faz 1 `detail` + 2 `book` por ativo = 12 req/s com 4 ativos. Risco de 429/bloqueio Akamai.
- Fora da zona de interesse (`seconds_left > MAX_SECONDS_LEFT + 30`), fazer polling a cada **5 s**; dentro, **1 s**. Implementar em `AssetBot.tick()` com `self._next_poll`.
- Em `GateClient._get()`: em HTTP 429 ou 403, `await asyncio.sleep(10)` e logar WARNING; após 3 falhas seguidas recriar `AsyncSession`.

### 6. Reconexão / resiliência do loop
- Envolver `main()` em loop `while True: try: ... except Exception: log + sleep(5)` para o bot não morrer por exceção não tratada.
- Enviar alerta Telegram em caso de queda e de kill switch (`Risk` recebe `notifier`).

### 7. Persistência de estado
`entered_events` / `settled_events` ficam só em memória. Reiniciar o bot no meio de uma janela permite re-entrar.
- Em `Risk.allowed()`, consultar o banco: `SELECT 1 FROM trades WHERE event_id=?` em vez do set em memória.
- Na inicialização, carregar em `closing` os `event_id` de trades com `result IS NULL` para liquidar após restart.

### 8. Horário do servidor
`time.time()` local vs. `start_date/end_date` da Gate. Se o relógio do Windows desviar 2–3 s, `seconds_left` fica errado no momento mais crítico.
- Na inicialização, chamar `GET https://api.gateio.ws/api/v4/spot/time` e calcular `offset = server_time/1000 - time.time()`. Aplicar o offset em todos os cálculos de `seconds_left`.

---

## P3 — Qualidade dos dados para o backtest

### 9. Snapshot incompleto
Adicionar ao `snapshots`: `winning_index_live` (líder atual vindo do detail), `up_bid_qty`, `down_bid_qty`, `twap_n`. Ajustar `SCHEMA`, `Collector.snapshot()` e `backtest.py`.

### 10. Backtest mais informativo
- Além do bucket por preço de share, imprimir tabela por **distância** (`<0.03%`, `0.03–0.06`, `0.06–0.1`, `>0.1`) e por **segundos restantes** (`15–30`, `30–45`, `45–60`, `60–75`).
- Calcular PnL líquido com taxa: ler `GET /apiw/v2/event-contract/fee/current` uma vez, salvar em `.env` como `FEE_PCT`, e descontar no `backtest.py` e no `executor.settle()`.
- Avaliar apenas **1 sinal por janela** (o primeiro que atender) — hoje conta todos os snapshots que passam, inflando `n`.

### 11. Resultado da janela via `final price`
`detail.crypto_price` no momento do settle não é o preço de liquidação oficial. Testar `GET /apiw/v2/event-contract/events/price-to-beat-final-price/{event_id}` alguns segundos após `closed=True`; se retornar `data`, gravar em `windows.settled_price`.

---

## P4 — Higiene

### 12. Segredos
- Adicionar `.gitignore` com `.env`, `data/`, `__pycache__/`.
- **Rotacionar** as chaves `GATE_API_KEY/SECRET` e o token do Telegram que foram colados em chat: considerar comprometidos.

### 13. Limpeza
- `spot_feed.py`: renomear para `price_history.py` (não é mais feed WS).
- `config.api_key/api_secret` não são usados pelo bot (Event Contracts usa cookie, não API v4). Manter mas documentar no `.env.example`.
- Remover `Signal.reason` do Telegram em produção se ficar verboso; manter no log.

---

## Ordem de execução sugerida
1 → 3 → 4 → 5 → 7 → 8 → 9 → 10 → 6 → 11 → 12 → 13 → 2 (só quando for para `live`).

## Critério de aceite
- `python -m compileall .` sem erro.
- Rodar 10 min em `paper`: zero exceptions no log, snapshots gravados, polling 5 s fora da zona e 1 s dentro.
- `python backtest.py` imprime tabelas por share / distância / tempo com `n`, `winrate`, `EV líquido`.
- Reiniciar o bot no meio de uma janela com trade aberto → trade é liquidado após a janela fechar, sem re-entrada.
