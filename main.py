"""Loop principal.

A cada tick por ativo (1s dentro da zona de interesse, 5s fora):
  1. garante o evento 5m vigente (reconsulta a cada EVENT_REFRESH_SEC)
  2. detail -> strike, crypto_current_price (fonte oficial), resultado
  3. book -> asks efetivas Up/Down
  4. grava snapshot, avalia estrategia, executa (paper ou live)
  5. ao fechar a janela -> liquida trades e registra resultado oficial

Uso:  pip install -r requirements.txt && python main.py
"""

import asyncio
import logging
import time
from dataclasses import dataclass

from collector import Collector
from config import SETTINGS
from executor import Executor
from gate_client import EventWindow, GateClient
from mm import MarketMaker
from notifier import Notifier
from price_history import PriceHistory
from risk import Risk
from strategy import should_enter

logging.basicConfig(
    level=getattr(logging, SETTINGS.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("main")

POLL_ACTIVE = 1.0        # dentro da zona de entrada
POLL_IDLE = 5.0          # fora da zona
EVENT_REFRESH_SEC = 20
ZONE_MARGIN_SEC = 30     # entra em modo ativo um pouco antes da janela de entrada


@dataclass
class PendingWindow:
    event_id: str
    window_start: float
    window_end: float


class AssetBot:
    def __init__(self, asset, gate, hist, collector, risk, executor,
                 notifier, mm=None):
        self.asset = asset
        self.gate = gate
        self.hist = hist
        self.collector = collector
        self.risk = risk
        self.executor = executor
        self.notifier = notifier
        self.mm = mm
        self.window: EventWindow | None = None
        self.settled_events: set[str] = set()
        self.closing: dict[str, PendingWindow] = {}
        self._next_refresh = 0.0
        self._next_poll = 0.0

    def restore_open_trades(self):
        """Re-registra janelas com trades abertos (apos restart)."""
        for eid, asset, w_start, w_end in self.collector.open_trade_events():
            if asset == self.asset and eid not in self.settled_events:
                self.closing[eid] = PendingWindow(eid, w_start or 0, w_end or 0)
                log.info("%s: restaurada janela pendente %s", self.asset, eid)

    async def refresh_event(self):
        try:
            ev = await self.gate.current_event(self.asset)
        except Exception as exc:
            log.warning("%s current_event: %s", self.asset, exc)
            return
        if self.window and (not ev or ev.event_id != self.window.event_id):
            if self.window.event_id not in self.settled_events:
                self.closing[self.window.event_id] = PendingWindow(
                    self.window.event_id, self.window.window_start,
                    self.window.window_end)
        self.window = ev

    async def settle_closing(self):
        for eid, w in list(self.closing.items()):
            try:
                detail = await self.gate.event_detail(eid)
            except Exception as exc:
                log.warning("%s detail(settle): %s", self.asset, exc)
                continue
            if detail.closed:
                # resultado derivado de final_price vs strike (fonte oficial).
                # winning_index e transitorio no fechamento -> so cross-check.
                ref = detail.final_price or detail.crypto_price
                if not ref or not detail.strike:
                    continue  # espera o dado oficial preencher
                result = "UP" if ref >= detail.strike else "DOWN"
                if detail.winning_index in (0, 1):
                    official = "UP" if detail.winning_index == 0 else "DOWN"
                    if official != result:
                        continue  # indice ainda nao estabilizou; tenta no prox tick
                settled = detail.final_price or detail.crypto_price
                self.collector.window(
                    eid, self.asset, w.window_start, w.window_end,
                    detail.strike, result, settled)
                if self.mm:
                    await self.mm.settle(eid, result)
                await self.executor.settle(eid, result, self.asset)
                self.settled_events.add(eid)
                del self.closing[eid]
                log.info("%s janela %s -> %s (settled=%s strike=%.2f)",
                         self.asset, eid, result, settled, detail.strike)

    async def tick(self):
        now = self.gate.now()
        if now < self._next_poll:
            return
        if now >= self._next_refresh:
            await self.refresh_event()
            self._next_refresh = now + EVENT_REFRESH_SEC

        await self.settle_closing()

        w = self.window
        if not w or not (w.window_start <= now < w.window_end):
            self._next_poll = now + POLL_IDLE
            return

        secs_left = w.window_end - now
        in_zone = secs_left <= SETTINGS.max_seconds_left + ZONE_MARGIN_SEC
        self._next_poll = now + (POLL_ACTIVE if in_zone else POLL_IDLE)
        if not in_zone:
            return

        # zona ativa: detail + book + snapshot + estrategia
        try:
            detail = await self.gate.event_detail(w.event_id)
        except Exception as exc:
            log.warning("%s detail: %s", self.asset, exc)
            return
        self.hist.record(self.asset, detail.crypto_price)

        try:
            book = await self.gate.event_book(w.event_id, detail.market_id)
        except Exception as exc:
            log.warning("%s book: %s", self.asset, exc)
            return

        spot = detail.crypto_price
        twap, twap_n = self.hist.twap_since(self.asset, w.window_start)

        self.collector.snapshot(
            self.asset, w.event_id, w.window_start, w.window_end, secs_left,
            detail.strike, spot, twap, twap_n, detail.winning_index, book)

        # fill de ordens maker pendentes (paper)
        await self.executor.check_pending(w.event_id, secs_left)

        if SETTINGS.strategy == "mm" and self.mm:
            await self.mm.check_fills(w.event_id, book, secs_left)
            self.mm.maybe_quote(w.event_id, detail.market_id, self.asset,
                                book, secs_left, w.window_start, w.window_end)
            return

        sig = should_enter(
            spot=spot, strike=detail.strike, twap_partial=twap, twap_n=twap_n,
            seconds_left=secs_left, book=book,
            spot_15s_ago=self.hist.price_ago(self.asset, 15))

        if (sig and not self.executor.has_pending(w.event_id)
                and await self.risk.allowed(w.event_id)):
            await self.executor.enter(
                w.event_id, detail.market_id, self.asset, sig,
                token_ids=detail.token_ids,
                w_start=w.window_start, w_end=w.window_end)


async def _run_once():
    errs = SETTINGS.validate()
    for e in errs:
        log.error("CONFIG: %s", e)
    if errs:
        raise SystemExit("Corrija o .env")

    log.info("modo=%s ativos=%s stake=%.2f", SETTINGS.mode, SETTINGS.assets,
             SETTINGS.stake_usdt)

    collector = Collector(SETTINGS.db_path)
    hist = PriceHistory()
    gate = GateClient()
    await gate.sync_time()
    notifier = Notifier()
    risk = Risk(collector, notifier)
    executor = Executor(gate, collector, notifier)
    mm = MarketMaker(collector, notifier) if SETTINGS.strategy == "mm" else None
    bots = [AssetBot(a, gate, hist, collector, risk, executor, notifier, mm)
            for a in SETTINGS.assets]
    for b in bots:
        b.restore_open_trades()

    await notifier.send(
        f"bot5minutos ON [{SETTINGS.mode}] ativos={','.join(SETTINGS.assets)}")

    try:
        while True:
            results = await asyncio.gather(*(b.tick() for b in bots),
                                           return_exceptions=True)
            for r in results:
                if isinstance(r, Exception):
                    log.error("tick: %s", r)
            await asyncio.sleep(0.3)
    finally:
        await gate.close()
        await notifier.close()
        collector.close()


async def main():
    """Loop com resiliencia: excecao nao tratada -> reinicia em 5s."""
    while True:
        try:
            await _run_once()
            return
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as exc:
            log.error("bot caiu: %s; reiniciando em 5s", exc)
            await asyncio.sleep(5)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
