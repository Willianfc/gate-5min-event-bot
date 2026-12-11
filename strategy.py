"""Estrategia fim-de-janela (ver PLANO.md secao 1).

should_enter() e funcao pura: recebe o snapshot e retorna Signal ou None.
Todos os limites vem de config.SETTINGS (env).
"""

import logging
from dataclasses import dataclass

from config import SETTINGS

log = logging.getLogger(__name__)

# Amostras minimas de preco dentro da janela p/ confiar no TWAP parcial
MIN_TWAP_SAMPLES = 60
TICK = 0.01


@dataclass
class Signal:
    side: str              # "Up" | "Down"
    taker_price: float     # ask efetiva (pagaria 7% de taxa)
    maker_price: float     # bid a postar (0% de taxa)
    ask_qty: float
    distance_pct: float
    seconds_left: float
    reason: str


def _effective_prices(top):
    """(taker_price, maker_price) considerando livro espelhado."""
    taker = top.ask
    if top.bid:
        maker = min(top.bid + SETTINGS.maker_ticks_above * TICK, top.ask - TICK)
    else:
        maker = max(top.ask - TICK, TICK)
    return taker, maker


def should_enter(*, spot, strike, twap_partial, twap_n, seconds_left,
                 book, spot_15s_ago) -> Signal | None:
    if spot is None or not strike or seconds_left is None:
        return None

    if not (SETTINGS.min_seconds_left <= seconds_left <= SETTINGS.max_seconds_left):
        return None

    diff = spot - strike
    distance_pct = abs(diff) / strike * 100
    if distance_pct < SETTINGS.min_distance_pct:
        return None

    side = "Up" if diff > 0 else "Down"

    if twap_n < MIN_TWAP_SAMPLES or twap_partial is None:
        return None
    twap_ok = twap_partial > strike if side == "Up" else twap_partial < strike
    if not twap_ok:
        return None

    top = book.up if side == "Up" else book.down
    if not top.ask:
        return None

    taker_price, maker_price = _effective_prices(top)
    taker_eff = taker_price * (1 + SETTINGS.taker_fee_pct / 100)
    maker_eff = maker_price * (1 + SETTINGS.maker_fee_pct / 100)
    # basta UM modo caber no teto; executor decide qual usar
    if min(taker_eff, maker_eff) > SETTINGS.max_share_price:
        return None

    if top.ask_qty < 6:
        return None

    if spot_15s_ago:
        move_pct = (spot - spot_15s_ago) / spot_15s_ago * 100
        if side == "Down" and move_pct > SETTINGS.max_reversal_pct:
            return None
        if side == "Up" and move_pct < -SETTINGS.max_reversal_pct:
            return None

    return Signal(
        side=side, taker_price=taker_price, maker_price=maker_price,
        ask_qty=top.ask_qty, distance_pct=distance_pct,
        seconds_left=seconds_left,
        reason=f"{side} dist={distance_pct:.3f}% twap_n={twap_n} "
               f"ask={taker_price} bid_alvo={maker_price} t={seconds_left:.0f}s",
    )
