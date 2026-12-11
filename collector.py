import os
import sqlite3
import time

from config import SETTINGS

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    ts REAL, asset TEXT, event_id TEXT,
    window_start REAL, window_end REAL, seconds_left REAL,
    strike REAL, spot REAL, twap_partial REAL, twap_n INTEGER,
    winning_index_live INTEGER,
    up_bid REAL, up_ask REAL, down_bid REAL, down_ask REAL,
    up_ask_qty REAL, down_ask_qty REAL,
    up_bid_qty REAL, down_bid_qty REAL
);
CREATE INDEX IF NOT EXISTS idx_snap_event ON snapshots(event_id, ts);

CREATE TABLE IF NOT EXISTS windows (
    event_id TEXT PRIMARY KEY, asset TEXT,
    window_start REAL, window_end REAL, strike REAL,
    result TEXT, settled_price REAL, settled_at REAL
);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL, event_id TEXT, asset TEXT, side TEXT,
    price REAL, qty REAL, stake REAL, mode TEXT,
    fill_status TEXT, result TEXT, pnl REAL,
    window_start REAL, window_end REAL
);
"""

NEW_SNAP_COLS = {
    "twap_n": "INTEGER", "winning_index_live": "INTEGER",
    "up_bid_qty": "REAL", "down_bid_qty": "REAL",
}
NEW_TRADE_COLS = {"window_start": "REAL", "window_end": "REAL",
                  "exec_mode": "TEXT", "fee_pct": "REAL", "fill_ts": "REAL",
                  "leg": "TEXT"}

SCHEMA_META = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Collector:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.db.executescript(SCHEMA_META)
        self._migrate()
        self.db.commit()

    # ---------- banca virtual (MODE=sim) ----------

    def meta_get(self, key, default=None):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def meta_set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, str(value)))
        self.db.commit()

    def paper_balance(self) -> float:
        v = self.meta_get("paper_balance")
        if v is None:
            self.meta_set("paper_balance", SETTINGS.paper_balance_start)
            return SETTINGS.paper_balance_start
        return float(v)

    def paper_move(self, delta: float) -> float:
        bal = self.paper_balance() + delta
        self.meta_set("paper_balance", round(bal, 8))
        return bal

    def _migrate(self):
        """Adiciona colunas novas em bancos criados por versoes antigas."""
        def cols(table):
            return {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
        for name, typ in NEW_SNAP_COLS.items():
            if name not in cols("snapshots"):
                self.db.execute(f"ALTER TABLE snapshots ADD COLUMN {name} {typ}")
        for name, typ in NEW_TRADE_COLS.items():
            if name not in cols("trades"):
                self.db.execute(f"ALTER TABLE trades ADD COLUMN {name} {typ}")

    def snapshot(self, asset, event_id, w_start, w_end, secs_left,
                 strike, spot, twap, twap_n, winning_index_live, book):
        self.db.execute(
            "INSERT INTO snapshots (ts,asset,event_id,window_start,window_end,"
            "seconds_left,strike,spot,twap_partial,twap_n,winning_index_live,"
            "up_bid,up_ask,down_bid,down_ask,up_ask_qty,down_ask_qty,"
            "up_bid_qty,down_bid_qty) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), asset, event_id, w_start, w_end, secs_left,
             strike, spot, twap, twap_n, winning_index_live,
             book.up.bid, book.up.ask, book.down.bid, book.down.ask,
             book.up.ask_qty, book.down.ask_qty,
             book.up.bid_qty, book.down.bid_qty))
        self.db.commit()

    def window(self, event_id, asset, w_start, w_end, strike, result, settled_price):
        self.db.execute(
            "INSERT OR REPLACE INTO windows VALUES (?,?,?,?,?,?,?,?)",
            (event_id, asset, w_start, w_end, strike, result, settled_price, time.time()))
        self.db.commit()

    def trade(self, event_id, asset, side, price, qty, stake, mode,
              fill_status, w_start=None, w_end=None,
              exec_mode=None, fee_pct=None, leg=None):
        cur = self.db.execute(
            "INSERT INTO trades (ts,event_id,asset,side,price,qty,stake,mode,"
            "fill_status,window_start,window_end,exec_mode,fee_pct,fill_ts,leg) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), event_id, asset, side.upper(), price, qty, stake,
             mode, fill_status, w_start, w_end, exec_mode, fee_pct,
             time.time(), leg))
        self.db.commit()
        return cur.lastrowid

    def settle_trade(self, trade_id, result, pnl):
        self.db.execute(
            "UPDATE trades SET result=?, pnl=? WHERE id=?", (result, pnl, trade_id))
        self.db.commit()

    def paper_fill_possible(self, event_id, side, price, since_ts) -> bool:
        """Algum snapshot posterior a `since_ts` teve ask <= price no lado?"""
        col = "up_ask" if side.upper() == "UP" else "down_ask"
        return self.db.execute(
            f"SELECT 1 FROM snapshots WHERE event_id=? AND ts>? "
            f"AND {col} <= ? LIMIT 1", (event_id, since_ts, price)
        ).fetchone() is not None

    def pending_trades(self, event_id):
        return self.db.execute(
            "SELECT id,side,qty,price,fee_pct,exec_mode FROM trades "
            "WHERE event_id=? AND result IS NULL AND qty>0",
            (event_id,)).fetchall()

    def event_has_trade(self, event_id) -> bool:
        return self.db.execute(
            "SELECT 1 FROM trades WHERE event_id=? LIMIT 1", (event_id,)
        ).fetchone() is not None

    def open_trade_events(self):
        """(event_id, asset, window_start, window_end) de trades sem resultado."""
        return self.db.execute(
            "SELECT DISTINCT event_id, asset, window_start, window_end "
            "FROM trades WHERE result IS NULL").fetchall()

    def day_stats(self):
        """(n_trades, pnl_fechado, exposicao_aberta) do dia corrente."""
        day_start = time.time() - (time.time() % 86400)
        n, pnl = self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(pnl),0) FROM trades "
            "WHERE ts>=? AND result IS NOT NULL", (day_start,)).fetchone()
        exposure = self.db.execute(
            "SELECT COALESCE(SUM(stake),0) FROM trades "
            "WHERE ts>=? AND result IS NULL", (day_start,)).fetchone()[0]
        total_n = self.db.execute(
            "SELECT COUNT(*) FROM trades WHERE ts>=?", (day_start,)).fetchone()[0]
        return total_n, pnl, exposure

    def close(self):
        self.db.close()
