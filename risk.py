import logging

from config import SETTINGS

log = logging.getLogger(__name__)


class Risk:
    def __init__(self, collector, notifier=None):
        self.collector = collector
        self.notifier = notifier
        self.halted = False

    async def refresh(self) -> bool:
        """Recalcula limites do dia. Chamar antes de cada entrada."""
        if self.halted:
            return False
        trades_today, pnl_today, exposure = self.collector.day_stats()
        worst_case = pnl_today - exposure  # se tudo aberto zerar
        if worst_case <= -SETTINGS.daily_loss_limit_usdt:
            self.halted = True
            msg = (f"KILL SWITCH: pior cenario do dia {worst_case:.2f} "
                   f"(pnl {pnl_today:+.2f} - exposicao {exposure:.2f}) "
                   f"<= limite {-SETTINGS.daily_loss_limit_usdt:.2f}")
            log.error(msg)
            if self.notifier:
                await self.notifier.send(msg)
            return False
        if trades_today >= SETTINGS.max_trades_per_day:
            self.halted = True
            msg = (f"KILL SWITCH: {trades_today} trades hoje >= "
                   f"limite {SETTINGS.max_trades_per_day}")
            log.error(msg)
            if self.notifier:
                await self.notifier.send(msg)
            return False
        return True

    async def allowed(self, event_id: str) -> bool:
        if self.collector.event_has_trade(event_id):
            return False  # max 1 entrada por janela (persistente)
        return await self.refresh()
