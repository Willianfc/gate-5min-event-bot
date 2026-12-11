"""Backtest comparativo maker / taker / hybrid sobre snapshots do SQLite.

1 sinal por janela (o primeiro valido). Fill maker = existe snapshot nos
MAKER_TIMEOUT_SEC seguintes com ask <= maker_price. Fallback hybrid = taker
na ask do proximo snapshot (se ainda >= min_secs).

    python backtest.py [--db data/bot.sqlite] [--min-dist 0.03]
                       [--max-price 0.78] [--max-secs 75] [--min-secs 15]
                       [--maker-timeout 8] [--hybrid-min-secs 25] [--twap-n 60]
"""

import argparse
import os
import sqlite3
from collections import defaultdict

TAKER_FEE = float(os.getenv("TAKER_FEE_PCT", "7") or 7)
MAKER_FEE = float(os.getenv("MAKER_FEE_PCT", "0") or 0)
TICK = 0.01


def load_signals(db_path, min_dist, max_secs, min_secs, twap_n_min):
    db = sqlite3.connect(db_path)
    rows = db.execute("""
        SELECT s.event_id, s.ts, s.seconds_left, s.strike, s.spot,
               s.twap_partial, s.twap_n,
               s.up_ask, s.down_ask, s.up_bid, s.down_bid, w.result
        FROM snapshots s JOIN windows w ON w.event_id = s.event_id
        WHERE w.result IN ('UP','DOWN')
        ORDER BY s.event_id, s.ts
    """).fetchall()

    events = defaultdict(list)
    for r in rows:
        events[r[0]].append(r)

    signals = []
    for eid, snaps in events.items():
        for i, (e, ts, secs, strike, spot, twap, twap_n,
                ua, da, ub, dbid, result) in enumerate(snaps):
            if None in (secs, strike, spot, result) or not strike:
                continue
            if not (min_secs <= secs <= max_secs):
                continue
            diff = spot - strike
            dist = abs(diff) / strike * 100
            if dist < min_dist:
                continue
            side = "UP" if diff > 0 else "DOWN"
            if twap_n is None or twap_n < twap_n_min or twap is None:
                continue
            if (side == "UP") != (twap > strike):
                continue
            ask = ua if side == "UP" else da
            bid = ub if side == "UP" else dbid
            if not ask:
                continue
            # 1 sinal por janela: para no primeiro qualificado
            signals.append(dict(
                eid=eid, ts=ts, secs=secs, side=side, ask=ask,
                maker=min(bid + TICK, ask - TICK) if bid else ask - TICK,
                dist=dist, result=result,
                future=snaps[i + 1:]))
            break
    return signals


def eval_modes(signals, max_price, maker_timeout, hybrid_min_secs, min_secs):
    out = defaultdict(lambda: [0, 0, 0, 0.0])  # modo -> [sinais, fills, wins, pnl]

    def pnl(price, fee, won):
        return ((1 - price) if won else -price) - price * fee / 100

    for s in signals:
        side_up = s["side"] == "UP"
        # --- taker ---
        if s["ask"] * (1 + TAKER_FEE / 100) <= max_price:
            won = s["side"] == s["result"]
            st = out["taker"]
            st[0] += 1; st[1] += 1; st[2] += won
            st[3] += pnl(s["ask"], TAKER_FEE, won)
        # --- maker ---
        fill_ts = None
        for f in s["future"]:
            if f[1] - s["ts"] > maker_timeout:
                break
            fask = f[7] if side_up else f[8]
            if fask and fask <= s["maker"]:
                fill_ts = f[1]
                break
        st = out["maker"]
        if s["maker"] <= max_price:
            st[0] += 1
            if fill_ts:
                won = s["side"] == s["result"]
                st[1] += 1; st[2] += won
                st[3] += pnl(s["maker"], MAKER_FEE, won)
        # --- hybrid ---
        st = out["hybrid"]
        st[0] += 1
        filled = False
        if s["maker"] <= max_price and fill_ts:
            won = s["side"] == s["result"]
            st[1] += 1; st[2] += won
            st[3] += pnl(s["maker"], MAKER_FEE, won)
            filled = True
        if not filled and s["future"]:
            nxt = s["future"][0]
            if nxt[2] >= min_secs:
                fask = nxt[7] if side_up else nxt[8]
                if fask and fask * (1 + TAKER_FEE / 100) <= max_price:
                    won = s["side"] == s["result"]
                    st[1] += 1; st[2] += won
                    st[3] += pnl(fask, TAKER_FEE, won)

    print(f"{'modo':>8} {'sinais':>7} {'fills':>6} {'fill%':>7} "
          f"{'winrate':>8} {'EV/contr':>9}")
    for modo, (n, f, w, p) in out.items():
        if n:
            print(f"{modo:>8} {n:>7} {f:>6} {f / n:>7.1%} "
                  f"{(w / f if f else 0):>8.1%} {(p / f if f else 0):>+9.4f}")


def run(db_path, min_dist, max_price, max_secs, min_secs,
        maker_timeout, hybrid_min_secs, twap_n):
    signals = load_signals(db_path, min_dist, max_secs, min_secs, twap_n)
    print(f"sinais (1/janela): {len(signals)} | taker={TAKER_FEE}% maker={MAKER_FEE}%")
    eval_modes(signals, max_price, maker_timeout, hybrid_min_secs, min_secs)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/bot.sqlite")
    ap.add_argument("--min-dist", type=float, default=0.03)
    ap.add_argument("--max-price", type=float, default=0.78)
    ap.add_argument("--max-secs", type=float, default=75)
    ap.add_argument("--min-secs", type=float, default=15)
    ap.add_argument("--maker-timeout", type=float, default=8)
    ap.add_argument("--hybrid-min-secs", type=float, default=25)
    ap.add_argument("--twap-n", type=int, default=60)
    a = ap.parse_args()
    run(a.db, a.min_dist, a.max_price, a.max_secs, a.min_secs,
        a.maker_timeout, a.hybrid_min_secs, a.twap_n)
