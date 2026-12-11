"""Historico de precos do ativo (fonte: crypto_current_price do evento).

Amostrado a cada tick do loop. Usado para:
- twap_since(t): TWAP parcial da janela + n de amostras (media aprox. de liquidacao)
- price_ago(s): filtro de momentum/reversao
"""

import collections
import time

HISTORY_SEC = 600  # cobre janela de 5 min com folga


class PriceHistory:
    def __init__(self):
        self._data: dict[str, collections.deque] = collections.defaultdict(collections.deque)

    def record(self, symbol: str, price: float, ts: float | None = None):
        if not price:
            return
        ts = ts or time.time()
        dq = self._data[symbol]
        dq.append((ts, float(price)))
        while dq and dq[0][0] < ts - HISTORY_SEC:
            dq.popleft()

    def price(self, symbol: str) -> float | None:
        dq = self._data.get(symbol)
        return dq[-1][1] if dq else None

    def price_ago(self, symbol: str, secs: float) -> float | None:
        dq = self._data.get(symbol)
        if not dq:
            return None
        target = time.time() - secs
        for ts, p in reversed(dq):
            if ts <= target:
                return p
        return dq[0][1]

    def twap_since(self, symbol: str, ts_start: float) -> tuple[float | None, int]:
        """Retorna (media, n_amostras) dos ticks desde ts_start."""
        dq = self._data.get(symbol)
        if not dq:
            return None, 0
        pts = [p for ts, p in dq if ts >= ts_start]
        return (sum(pts) / len(pts), len(pts)) if pts else (None, 0)
