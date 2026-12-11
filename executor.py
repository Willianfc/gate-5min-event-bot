import asyncio
import logging
import time

from config import SETTINGS

log = logging.getLogger(__name__)

# Regras do produto: ordem min ~5 USDT, preco 0.01-0.99, min ~6 contratos
MIN_ORDER_USDT = 5.0
MIN_CONTRACTS = 6
ORDER_CONFIRM_WAIT = 3.0


class Executor:
    def __init__(self, gate, collector, notifier):
        self.gate = gate
        self.collector = collector
        self.notifier = notifier
        # ordens maker pendentes (paper): event_id -> dict
        self.pending: dict[str, dict] = {}

    def has_pending(self, event_id: str) -> bool:
        return event_id in self.pending

    # ---------- entrada ----------

    async def enter(self, event_id: str, market_id: str, asset: str, signal,
                    token_ids: list = None, w_start: float = None,
                    w_end: float = None) -> int | None:
        self._token_id = None
        if token_ids and len(token_ids) >= 2:
            self._token_id = token_ids[0] if signal.side == "Up" else token_ids[1]
        mode = SETTINGS.exec_mode
        if mode == "hybrid" and signal.seconds_left < SETTINGS.hybrid_taker_min_secs:
            mode = "taker"

        if mode == "taker":
            return await self._enter_taker(
                event_id, market_id, asset, signal, signal.taker_price,
                SETTINGS.taker_fee_pct, w_start, w_end)
        return await self._enter_maker(
            event_id, market_id, asset, signal, mode, w_start, w_end)

    async def _enter_taker(self, event_id, market_id, asset, signal,
                           price, fee_pct, w_start, w_end):
        price = min(round(price, 2), SETTINGS.max_share_price)
        if not (0.01 <= price <= 0.99):
            log.warning("preco fora da faixa: %s", price)
            return None

        qty = max(int(SETTINGS.stake_usdt / price) + 1, MIN_CONTRACTS)
        fill = "paper_fill"

        if SETTINGS.live:
            resp = await self.gate.place_event_order(
                event_id, market_id, signal.side, price, qty,
                token_id=self._token_id, limit=False)
            log.info("LIVE taker %s %s @%.3f x%d -> %s",
                     asset, signal.side, price, qty, resp)
            fill = await self._confirm_fill(event_id, market_id, asset)
            if fill is None:
                return None
        else:
            if signal.ask_qty < qty:
                qty = int(signal.ask_qty)
                fill = "paper_partial"
                if qty < MIN_CONTRACTS:
                    log.info("PAPER skip: liquidez %.0f < min %d",
                             signal.ask_qty, MIN_CONTRACTS)
                    return None
            log.info("PAPER taker %s %s @%.3f x%d ($%.2f) | %s",
                     asset, signal.side, price, qty, qty * price, signal.reason)

        return await self._record(event_id, asset, signal, price, qty,
                                  fill, "taker", fee_pct, w_start, w_end)

    async def _enter_maker(self, event_id, market_id, asset, signal,
                           mode, w_start, w_end):
        price = round(signal.maker_price, 2)
        if not (0.01 <= price <= 0.99):
            return None
        qty = max(int(SETTINGS.stake_usdt / price) + 1, MIN_CONTRACTS)

        if SETTINGS.live:
            await self.gate.place_event_order(
                event_id, market_id, signal.side, price, qty,
                token_id=self._token_id, limit=True)
            deadline = time.time() + SETTINGS.maker_timeout_sec
            while time.time() < deadline:
                await asyncio.sleep(1)
                try:
                    open_orders = await self.gate.open_orders(event_id, market_id)
                except Exception as exc:
                    log.warning("%s open_orders: %s", asset, exc)
                    break
                if not open_orders:
                    return await self._record(
                        event_id, asset, signal, price, qty, "maker_filled",
                        "maker", SETTINGS.maker_fee_pct, w_start, w_end)
            await self._safe_cancel(event_id, market_id, asset)
            if mode == "hybrid" and signal.seconds_left - SETTINGS.maker_timeout_sec >= SETTINGS.min_seconds_left:
                log.info("%s maker nao preencheu; fallback taker", asset)
                return await self._enter_taker(
                    event_id, market_id, asset, signal, signal.taker_price,
                    SETTINGS.taker_fee_pct, w_start, w_end)
            return None

        # paper maker: registra intencao; fill confirmado em check_pending()
        self.pending[event_id] = dict(
            market_id=market_id, asset=asset, signal=signal,
            price=price, qty=qty, ts=time.time(),
            deadline=time.time() + SETTINGS.maker_timeout_sec,
            mode=mode, w_start=w_start, w_end=w_end)
        log.info("PAPER maker bid %s %s @%.3f x%d pendente | %s",
                 asset, signal.side, price, qty, signal.reason)
        return None

    async def _safe_cancel(self, event_id, market_id, asset):
        try:
            await self.gate.cancel_by_market(event_id, market_id)
        except Exception as exc:
            log.error("%s cancel falhou: %s", asset, exc)

    # ---------- fill de ordens maker pendentes (paper) ----------

    async def check_pending(self, event_id: str, seconds_left: float):
        """Chamado a cada tick: verifica se a ask cruzou nosso bid."""
        p = self.pending.get(event_id)
        if not p:
            return
        now = time.time()
        side_col = p["signal"].side.upper()
        if self.collector.paper_fill_possible(event_id, side_col, p["price"], p["ts"]):
            del self.pending[event_id]
            await self._record(
                event_id, p["asset"], p["signal"], p["price"], p["qty"],
                "paper_maker_filled", "maker", SETTINGS.maker_fee_pct,
                p["w_start"], p["w_end"])
            return
        if now >= p["deadline"]:
            del self.pending[event_id]
            # registra tentativa nao preenchida p/ medir fill-rate (qty=0)
            tid = await self._record(
                event_id, p["asset"], p["signal"], p["price"], 0,
                "paper_maker_unfilled", "maker", SETTINGS.maker_fee_pct,
                p["w_start"], p["w_end"], notify=False)
            if p["mode"] == "hybrid" and seconds_left >= SETTINGS.min_seconds_left:
                log.info("%s maker sem fill; fallback taker", p["asset"])
                await self._enter_taker(
                    event_id, p["market_id"], p["asset"], p["signal"],
                    p["signal"].taker_price, SETTINGS.taker_fee_pct,
                    p["w_start"], p["w_end"])

    # ---------- registro / confirmacao / settle ----------

    async def _record(self, event_id, asset, signal, price, qty, fill,
                      exec_mode, fee_pct, w_start, w_end, notify=True):
        stake = qty * price
        if SETTINGS.mode == "sim" and qty > 0:
            bal = self.collector.paper_balance()
            if stake > bal:
                log.info("SIM skip: stake %.2f > banca %.2f", stake, bal)
                return None
            self.collector.paper_move(-stake)
        if notify:
            await self.notifier.send(
                f"[{SETTINGS.mode.upper()}] {asset} {signal.side} @{price:.3f} "
                f"x{qty} (${stake:.2f}) [{exec_mode}:{fill}]\n{signal.reason}")
        return self.collector.trade(
            event_id=event_id, asset=asset, side=signal.side,
            price=price, qty=qty, stake=stake, mode=SETTINGS.mode,
            fill_status=fill, w_start=w_start, w_end=w_end,
            exec_mode=exec_mode, fee_pct=fee_pct)

    async def _confirm_fill(self, event_id: str, market_id: str, asset: str) -> str | None:
        await asyncio.sleep(ORDER_CONFIRM_WAIT)
        try:
            open_orders = await self.gate.open_orders(event_id, market_id)
        except Exception as exc:
            log.warning("%s open_orders falhou: %s (assumindo filled)", asset, exc)
            return "filled_unconfirmed"
        if not open_orders:
            return "filled"
        log.warning("%s ordem ainda aberta; cancelando", asset)
        await self._safe_cancel(event_id, market_id, asset)
        return None

    async def settle(self, event_id: str, result: str, asset: str):
        for row in self.collector.pending_trades(event_id):
            trade_id, side, qty, price, fee_pct = row[0], row[1], row[2], row[3], row[4]
            exec_mode = row[5] if len(row) > 5 else None
            fee_pct = fee_pct or 0.0
            won = side == result.upper()
            pnl = qty * (1.0 - price) if won else -qty * price
            pnl -= qty * price * fee_pct / 100
            if SETTINGS.mode == "sim" and exec_mode != "mm":
                credit = qty * 1.0 if won else 0.0
                self.collector.paper_move(credit - qty * price * fee_pct / 100)
            self.collector.settle_trade(trade_id, result.upper(), pnl)
            log.info("settle trade %d: %s -> %s pnl=%+.2f",
                     trade_id, side, result, pnl)
            await self.notifier.send(
                f"[{SETTINGS.mode.upper()}] {asset} janela {result}: "
                f"{side} -> pnl {pnl:+.2f} USDT")
