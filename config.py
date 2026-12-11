import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _f(key: str, default: float) -> float:
    v = os.getenv(key)
    return float(v) if v not in (None, "") else default


def _i(key: str, default: int) -> int:
    v = os.getenv(key)
    return int(v) if v not in (None, "") else default


def _s(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


@dataclass(frozen=True)
class Settings:
    api_key: str = _s("GATE_API_KEY")
    api_secret: str = _s("GATE_API_SECRET")
    telegram_token: str = _s("TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = _s("TELEGRAM_CHAT_ID")
    mode: str = _s("MODE", "paper")  # paper | live
    assets: tuple = tuple(a.strip().upper() for a in _s("ASSETS", "BNB").split(",") if a.strip())
    stake_usdt: float = _f("STAKE_USDT", 5.0)
    max_seconds_left: int = _i("MAX_SECONDS_LEFT", 75)
    min_seconds_left: int = _i("MIN_SECONDS_LEFT", 15)
    min_distance_pct: float = _f("MIN_DISTANCE_PCT", 0.03)
    max_share_price: float = _f("MAX_SHARE_PRICE", 0.78)
    max_reversal_pct: float = _f("MAX_REVERSAL_PCT", 0.015)
    daily_loss_limit_usdt: float = _f("DAILY_LOSS_LIMIT_USDT", 30.0)
    max_trades_per_day: int = _i("MAX_TRADES_PER_DAY", 40)
    strategy: str = _s("STRATEGY", "edge")   # edge | mm (market making)
    paper_balance_start: float = _f("PAPER_BALANCE_START", 10.0)
    mm_max_sum: float = _f("MM_MAX_SUM", 0.97)     # posta dois lados se bid_up+bid_down <= isto
    mm_ticks_above: int = _i("MM_TICKS_ABOVE", 1)  # bid = best_bid + N ticks
    exec_mode: str = _s("EXEC_MODE", "hybrid")  # maker | taker | hybrid
    maker_ticks_above: int = _i("MAKER_TICKS_ABOVE", 1)
    maker_timeout_sec: int = _i("MAKER_TIMEOUT_SEC", 8)
    hybrid_taker_min_secs: int = _i("HYBRID_TAKER_MIN_SECS", 25)
    taker_fee_pct: float = _f("TAKER_FEE_PCT", 7.0)
    maker_fee_pct: float = _f("MAKER_FEE_PCT", 0.0)
    db_path: str = _s("DB_PATH", "data/bot.sqlite")
    log_level: str = _s("LOG_LEVEL", "INFO")

    event_cookie: str = _s("EVENT_COOKIE")
    event_device_token: str = _s("EVENT_DEVICE_TOKEN")
    event_csrftoken: str = _s("EVENT_CSRFTOKEN")

    @property
    def live(self) -> bool:
        return self.mode.lower() == "live"

    def validate(self) -> list[str]:
        errs = []
        if self.live and not self.event_cookie:
            errs.append("MODE=live exige EVENT_COOKIE (sessao logada, ver .env)")
        if self.live and not self.event_device_token:
            errs.append("MODE=live exige EVENT_DEVICE_TOKEN (header x-gate-device-token)")
        if not (0 < self.max_share_price < 1):
            errs.append("MAX_SHARE_PRICE deve estar entre 0 e 1")
        return errs


SETTINGS = Settings()
