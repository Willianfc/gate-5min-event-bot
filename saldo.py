"""Verifica se EVENT_COOKIE autentica e mostra saldo de Event Contracts.

    python saldo.py
"""

import asyncio

from config import SETTINGS
from gate_client import GateClient


async def main():
    if not SETTINGS.event_cookie:
        print("EVENT_COOKIE vazio no .env")
        print("Como obter: gate.com logado -> F12 -> Network -> qualquer")
        print("requisicao apiw -> copie o header 'cookie' inteiro.")
        return
    g = GateClient()
    try:
        b = await g.balance()
        print("saldo event-contract:", b)
    except Exception as exc:
        print("falhou:", exc)
    await g.close()


if __name__ == "__main__":
    asyncio.run(main())
