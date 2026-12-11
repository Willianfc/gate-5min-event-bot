"""Estrategia market making (STRATEGY=mm) — so em MODE=sim por enquanto.

Ideia: postar bid nos DOIS lados quando bid_up + bid_down <= MM_MAX_SUM.
Se ambos preenchem -> lucro garantido (1 - soma) * qty.
Se so um preenche -> vira posicao direcional comum.

Fill simulado como na vida real: sua bid so executa quando a ask do book
cruza/abaixa ate o seu preco (snapshots subsequentes).

Um par de quotes por janela. Banca virtual via collector.paper_move().
"""

import logging
import time
from dataclasses import dataclass, field

from config import SETTINGS

log = logging.getLogger(__name__)
TICK = 0.01


@dataclass
class MMPair:
    event_id: str
    asset: str
    market_id: str
    bid_up: float
    bid_down: float
    qty: int
    ts: float
    deadline: float
    filled_up: bool = False
    filled_down: bool = False
    expired: bool = False
    refunded: bool = False
    w_start: float = 0
    w_end: float = 0


class MarketMaker:
    """Gerencia quotes virtuais por janela."""

    def __init__(self, collector, notifier):
        self.collector = collector
        self.notifier = notifier
        self.active: dict[str, MMPair] = {}

    def maybe_quote(self, event_id, market_id, asset, book, secs_left,
                    w_start, w_end):
        """Posta par de bids se soma <= MM_MAX_SUM e tem banca."""
        if event_id in self.active or secs_left <= 30:
            return
        bid_up = book.up.bid + SETTINGS.mm_ticks_above * TICK
        bid_down = book.down.bid + SETTINGS.mm_ticks_above * TICK
        if bid_up + bid_down > SETTINGS.mm_max_sum:
            return
        # nao posta acima da ask (viraria taker)
        if bid_up >= book.up.ask or bid_down >= book.down.ask:
            return
        qty = max(int(SETTINGS.stake_usdt / max(bid_up, bid_down)) + 1, 6)
        cost = qty * (bid_up + bid_down)
        if cost > self.collector.paper_balance():
            log.info("%s mm skip: custo %.2f > banca %.2f",
                     asset, cost, self.collector.paper_balance())
            return
        self.collector.paper_move(-cost)
        self.active[event_id] = MMPair(
            event_id=event_id, asset=asset, market_id=market_id,
            bid_up=bid_up, bid_down=bid_down, qty=qty, ts=time.time(),
            deadline=time.time() + 30, w_start=w_start, w_end=w_end)
        log.info("MM %s bids up@%.2f down@%.2f x%d (soma %.3f, custo %.2f)",
                 asset, bid_up, bid_down, qty, bid_up + bid_down, cost)

    async def check_fills(self, event_id, book, secs_left):
        """Bid enche quando a ask cruza seu preco."""
        p = self.active.get(event_id)
        if not p:
            return
        # expira quote perto do fim ou apos deadline — MM real cancela
        if not p.expired and (time.time() > p.deadline or secs_left <= 12):
            p.expired = True
            if not p.refunded:
                p.refunded = True
                refund = p.qty * (p.bid_up * int(not p.filled_up)
                                  + p.bid_down * int(not p.filled_down))
                if refund:
                    self.collector.paper_move(refund)
            if not p.filled_up and not p.filled_down:
                self.active.pop(event_id, None)
                return
        if p.expired:
            return
        changed = False
        if not p.filled_up and book.up.ask and book.up.ask <= p.bid_up:
            p.filled_up = changed = True
            self.collector.trade(
                event_id, p.asset, "UP", p.bid_up, p.qty, p.qty * p.bid_up,
                SETTINGS.mode, "mm_filled", p.w_start, p.w_end,
                exec_mode="mm", fee_pct=0, leg="up")
        if not p.filled_down and book.down.ask and book.down.ask <= p.bid_down:
            p.filled_down = changed = True
            self.collector.trade(
                event_id, p.asset, "DOWN", p.bid_down, p.qty,
                p.qty * p.bid_down, SETTINGS.mode, "mm_filled",
                p.w_start, p.w_end, exec_mode="mm", fee_pct=0, leg="down")
        if changed:
            await self.notifier.send(
                f"[SIM-MM] {p.asset} fill up={p.filled_up} down={p.filled_down} "
                f"bids {p.bid_up}/{p.bid_down} x{p.qty}")

    async def settle(self, event_id, result):
        p = self.active.pop(event_id, None)
        if not p:
            return
        won_up = result.upper() == "UP"
        credit = p.qty * (int(p.filled_up and won_up)
                          + int(p.filled_down and not won_up))
        bal = self.collector.paper_move(credit)
        # pnl so das pernas preenchidas (nao preenchidas ja foram devolvidas)
        cost = p.qty * (p.bid_up * int(p.filled_up)
                        + p.bid_down * int(p.filled_down))
        pnl = credit - cost
        both = p.filled_up and p.filled_down
        log.info("MM settle %s %s: up=%s down=%s result=%s credit=%.2f pnl=%+.2f bal=%.2f",
                 p.asset, event_id, p.filled_up, p.filled_down,
                 result, credit, pnl, bal)
        await self.notifier.send(
            f"[SIM-MM] {p.asset} settle {result} {'AMBOS' if both else 'UM LADO'} "
            f"pnl {pnl:+.2f} | banca {bal:.2f}")

    def settle_expired(self, event_id):
        self.active.pop(event_id, None)
