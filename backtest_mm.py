"""Backtest do market making sobre snapshots historicos.

Replica mm.py: posta bids up/down (best_bid + ticks) quando soma <= max_sum;
fill quando ask <= bid; quote expira apos EXP_S ou secs_left <= CANCEL_S.
1 par de quotes por evento (mesma regra do sim ao vivo).
"""

import sqlite3
from collections import defaultdict

DB = "data/bot.sqlite"


def load():
    db = sqlite3.connect(DB)
    wins = {r[0]: (r[1], r[2]) for r in db.execute(
        "SELECT event_id, asset, result FROM windows WHERE result IS NOT NULL")}
    snaps = defaultdict(list)
    for r in db.execute(
            "SELECT event_id, ts, seconds_left, up_bid, up_ask, down_bid, down_ask "
            "FROM snapshots ORDER BY event_id, ts"):
        if r[0] in wins:
            snaps[r[0]].append(r)
    return wins, snaps


def run(max_sum, ticks, exp_s, cancel_s, stake=5.0):
    wins, snaps = load()
    tick = 0.01 * ticks
    n_quote = n_fill = n_both = n_winleg = 0
    pnl = 0.0
    leg_pnl = []
    for eid, ss in snaps.items():
        asset, result = wins[eid]
        pair = None
        for _, ts, secs, ub, ua, db_, da in ss:
            if pair is None:
                if secs <= 30 or ub is None or db_ is None:
                    continue
                bu, bd = ub + tick, db_ + tick
                if (bu <= 0 or bd <= 0 or bu + bd > max_sum
                        or bu >= ua or bd >= da):
                    continue
                qty = max(int(stake / max(bu, bd)) + 1, 6)
                pair = dict(bu=bu, bd=bd, qty=qty, t0=ts,
                            fu=False, fd=False, done=False)
                n_quote += 1
                continue
            p = pair
            if p["done"]:
                break
            if ts - p["t0"] > exp_s or secs <= cancel_s:
                p["done"] = True
                break
            if not p["fu"] and ua and ua <= p["bu"]:
                p["fu"] = True
            if not p["fd"] and da and da <= p["bd"]:
                p["fd"] = True
        if not pair:
            continue
        fu, fd, qty = pair["fu"], pair["fd"], pair["qty"]
        won_up = result.upper() == "UP"
        for filled, price, won in ((fu, pair["bu"], won_up),
                                   (fd, pair["bd"], not won_up)):
            if not filled:
                continue
            n_fill += 1
            n_winleg += int(won)
            leg = qty * ((1.0 - price) if won else -price)
            leg_pnl.append(leg)
            pnl += leg
        n_both += int(fu and fd)
    return dict(quotes=n_quote, fills=n_fill, both=n_both,
                winrate=100 * n_winleg / n_fill if n_fill else 0,
                pnl=pnl, avg=pnl / n_fill if n_fill else 0)


if __name__ == "__main__":
    print(f"{'max_sum':>7} {'ticks':>5} {'exp':>4} {'canc':>4} | "
          f"{'quotes':>6} {'fills':>5} {'both':>4} {'win%':>5} "
          f"{'pnl':>9} {'pnl/fill':>8}")
    for ms in (0.97, 0.95, 0.90, 0.85):
        for tk in (0, 1, 2):
            for ex in (30, 120):
                for cs in (12, 45):
                    r = run(ms, tk, ex, cs)
                    print(f"{ms:>7} {tk:>5} {ex:>4} {cs:>4} | "
                          f"{r['quotes']:>6} {r['fills']:>5} {r['both']:>4} "
                          f"{r['winrate']:>5.1f} {r['pnl']:>9.2f} {r['avg']:>8.3f}")
