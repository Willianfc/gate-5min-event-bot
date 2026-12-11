"""Cliente web interno da Gate para Event Contracts ("X Min Up or Down").

Endpoints descobertos no bundle do site (apiw = API web interna):
    GET  /apiw/v2/market_futures/contract_events/list   -> eventos abertos
    GET  /apiw/v2/event-contract/events/{id}            -> detalhe/strike/resultado
    GET  /apiw/v2/event-contract/events/price-to-beat-final-price/{id}
                                                        -> preco oficial de liquidacao
    GET  /apiw/v2/event-contract/book?event_id&market_id&outcome=Up|Down
    GET  /apiw/v2/event-contract/orders                 -> ordens abertas
    GET  /apiw/v2/event-contract/fee/current            -> taxa vigente
    POST /apiw/v2/event-contract/place-order
    POST /apiw/v2/event-contract/orders/cancel-by-market

Notas do protocolo:
- Book "mirrored": asks[Down] ~ 1 - bids[Up]. Ask efetiva de compra do
  outcome X = min(asks[X], 1 - best_bid[outro]).
- winning_outcome_index: 0='Up', 1='Down' (em 'outcomes'). Apos closed=True
  e o resultado oficial.
- crypto_current_price: preco do ativo pela MESMA fonte da liquidacao.
- TLS fingerprint via curl_cffi (impersonate chrome) -> passa no Akamai.
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass

from curl_cffi.requests import AsyncSession

from config import SETTINGS

log = logging.getLogger(__name__)

BASE = "https://www.gate.com"
API_V4 = "https://api.gateio.ws/api/v4"
LIST_URL = "/apiw/v2/market_futures/contract_events/list"
EVENT_URL = "/apiw/v2/event-contract/events/{}"
FINAL_PRICE_URL = "/apiw/v2/event-contract/events/price-to-beat-final-price/{}"
BOOK_URL = "/apiw/v2/event-contract/book"
ORDERS_URL = "/apiw/v2/event-contract/orders"
CANCEL_URL = "/apiw/v2/event-contract/orders/cancel-by-market"
ORDER_URL = "/apiw/v2/event-contract/place-order"
FEE_URL = "/apiw/v2/event-contract/fee/current"


@dataclass
class EventWindow:
    event_id: str
    asset: str
    slug: str
    window_start: float
    window_end: float
    price_type: str


@dataclass
class EventDetail:
    event_id: str
    market_id: str
    strike: float                # price_to_beat
    crypto_price: float          # fonte oficial de liquidacao
    winning_index: int           # -1 desconhecido; 0=Up 1=Down (transitorio no fechamento!)
    closed: bool
    token_ids: list              # [token_id Up, token_id Down] (ordem 'outcomes')
    final_price: float = 0.0     # preco oficial de liquidacao (campo do market)


@dataclass
class BookTop:
    bid: float
    ask: float                   # ask efetiva p/ COMPRAR esse outcome
    ask_qty: float
    bid_qty: float


@dataclass
class EventBook:
    up: BookTop
    down: BookTop


class GateClient:
    def __init__(self):
        self.http = self._new_session()
        self.time_offset = 0.0          # server_time - local_time
        self._fail_count = 0

    def _new_session(self) -> AsyncSession:
        headers = {}
        if SETTINGS.event_cookie:
            headers["Cookie"] = SETTINGS.event_cookie
        return AsyncSession(impersonate="chrome", headers=headers)

    def now(self) -> float:
        """Tempo corrente alinhado ao relogio do servidor."""
        return time.time() + self.time_offset

    async def sync_time(self):
        """Offset relogio-local vs servidor Gate (api v4 publica)."""
        try:
            r = await self.http.get(f"{API_V4}/spot/time", timeout=10)
            self.time_offset = r.json()["server_time"] / 1000 - time.time()
            log.info("offset relogio servidor: %+.2fs", self.time_offset)
        except Exception as exc:
            log.warning("sync_time falhou (%s); usando relogio local", exc)

    async def close(self):
        await self.http.close()

    async def _get(self, path: str, params: dict | None = None,
                   base: str = BASE) -> dict:
        try:
            r = await self.http.get(base + path, params=params, timeout=10)
            if r.status_code in (403, 429):
                self._fail_count += 1
                log.warning("gate %s -> HTTP %s (falhas=%d); aguardando 10s",
                            path, r.status_code, self._fail_count)
                if self._fail_count >= 3:
                    await self.http.close()
                    self.http = self._new_session()
                    self._fail_count = 0
                await asyncio.sleep(10)
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            self._fail_count = 0
            d = r.json()
        except RuntimeError:
            raise
        except Exception as exc:
            self._fail_count += 1
            raise RuntimeError(f"gate {path}: {exc}")
        if d.get("code") not in (0, None):
            raise RuntimeError(f"gate {path}: {d.get('code')} {d.get('message')}")
        return d.get("data", d)

    async def _post(self, path: str, body: dict) -> dict:
        headers = {"x-gate-device-token": SETTINGS.event_device_token,
                   "csrftoken": SETTINGS.event_csrftoken}
        r = await self.http.post(BASE + path, json=body,
                                 headers=headers, timeout=10)
        d = r.json()
        if d.get("code") not in (0, None):
            raise RuntimeError(f"{path} {r.status_code}: {d}")
        return d.get("data", d)

    # ---------- descoberta ----------

    async def current_event(self, asset: str) -> EventWindow | None:
        slug = f"{asset.lower()}-updown-5m"
        data = await self._get(LIST_URL)
        items = data if isinstance(data, list) else data.get("list", [])
        now = self.now()
        for it in items:
            if it.get("slug") != slug:
                continue
            start, end = float(it["start_date"]), float(it["end_date"])
            if start <= now < end:
                return EventWindow(
                    event_id=str(it["id"]), asset=asset, slug=slug,
                    window_start=start, window_end=end,
                    price_type=str(it.get("price_type", "TWAP")))
        return None

    # ---------- detalhe / strike / resultado ----------

    async def event_detail(self, event_id: str) -> EventDetail:
        d = await self._get(EVENT_URL.format(event_id))
        m = (d.get("markets") or [{}])[0]
        wi = m.get("winning_outcome_index")
        return EventDetail(
            event_id=event_id,
            market_id=str(m.get("id")),
            strike=float(m.get("price_to_beat") or d.get("price_to_beat") or 0),
            crypto_price=float(m.get("crypto_current_price") or 0),
            winning_index=int(wi) if wi is not None else -1,
            closed=bool(d.get("closed")),
            token_ids=[str(t) for t in (m.get("clob_token_ids") or [])],
            final_price=float(m.get("final_price") or 0))

    async def final_price(self, event_id: str) -> float | None:
        """Preco oficial de liquidacao (TWAP) apos a janela fechar."""
        try:
            r = await self.http.get(BASE + FINAL_PRICE_URL.format(event_id), timeout=10)
            log.debug("final_price %s raw: %s", event_id, r.text[:300])
            d = r.json().get("data")
        except Exception:
            return None
        if isinstance(d, dict):
            for k in ("final_price", "price", "settle_price"):
                if d.get(k) is not None:
                    return float(d[k])
            if d.get("data") is not None:
                try:
                    return float(d["data"])
                except (TypeError, ValueError):
                    return None
        if isinstance(d, (int, float)):
            return float(d)
        return None

    # ---------- order book ----------

    async def _side_book(self, event_id: str, market_id: str, outcome: str) -> tuple[list, list]:
        d = await self._get(BOOK_URL, params={
            "event_id": event_id, "market_id": market_id, "outcome": outcome})
        asks = [(float(a["price"]), float(a["size"])) for a in d.get("asks", [])]
        bids = [(float(b["price"]), float(b["size"])) for b in d.get("bids", [])]
        return asks, bids

    async def event_book(self, event_id: str, market_id: str) -> EventBook:
        (ua, ub), (da, db) = await asyncio.gather(
            self._side_book(event_id, market_id, "Up"),
            self._side_book(event_id, market_id, "Down"))

        def top(own_asks, own_bids, opp_bids) -> BookTop:
            eff_ask = own_asks[0][0] if own_asks else 1.0
            eff_qty = own_asks[0][1] if own_asks else 0.0
            if opp_bids:
                comp = 1.0 - opp_bids[0][0]  # mintar via lado oposto
                if comp < eff_ask:
                    eff_ask, eff_qty = comp, opp_bids[0][1]
            return BookTop(
                bid=own_bids[0][0] if own_bids else 0.0,
                ask=eff_ask, ask_qty=eff_qty,
                bid_qty=own_bids[0][1] if own_bids else 0.0)

        return EventBook(up=top(ua, ub, db), down=top(da, db, ub))

    # ---------- ordens / taxa ----------

    async def place_event_order(self, event_id: str, market_id: str,
                                side: str, price: float, qty: int,
                                token_id: str, limit: bool = False) -> dict:
        """Formato real capturado do site (place-order, content-type json).

        MARKET/FAK = taker (7%); LIMIT/GTC = maker (0%).
        size = n de shares; total_cost = USDT gasto (~ size*price).
        """
        body = {
            "amount_mode": "USDT",
            "biz_type": "event_contract",
            "client_order_id": f"ord_bot_{uuid.uuid4()}",
            "event_id": str(event_id),
            "market_id": str(market_id),
            "outcome": side,            # "Up" | "Down"
            "side": "BUY",
            "size": str(int(qty)),
            "token_id": str(token_id),
        }
        if limit:
            body.update({
                "order_mode": "LIMIT", "order_type": "GTC",
                "price": str(round(price, 2)),
                "total_cost": str(round(qty * price, 4)),
            })
        else:
            body.update({
                "order_mode": "MARKET", "order_type": "FAK",
                "total_cost": str(round(qty * price, 2)),
            })
        return await self._post(ORDER_URL, body)

    async def open_orders(self, event_id: str, market_id: str) -> list:
        d = await self._get(ORDERS_URL, params={
            "event_id": event_id, "market_id": market_id,
            "sub_website_id": 0})
        if isinstance(d, list):
            return d
        if not isinstance(d, dict):
            return []
        return d.get("items", d.get("list", d.get("orders", [])))

    async def cancel_by_market(self, event_id: str, market_id: str):
        return await self._post(CANCEL_URL, {
            "event_id": str(event_id), "market_id": str(market_id)})

    async def fee_current(self) -> dict:
        return await self._get(FEE_URL)

    async def balance(self) -> dict:
        """Saldo da conta de Event Contracts (requer EVENT_COOKIE)."""
        return await self._get("/apiw/v2/event-contract/balance")
