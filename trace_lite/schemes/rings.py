"""Деньги по кругу (собственный признак): сумма обошла несколько счетов и вернулась.

Зачем так делают: создать видимость оборота, запутать след или «отмыть» происхождение денег.
Простые правила такие операции пропускают: счета старые, время дневное, паузы дольше часа.

Срок отсчитывается от шага к шагу: следующий перевод должен уйти не позже чем через сутки.
Весь круг из шести счетов поэтому может занять до пяти суток.
"""

from __future__ import annotations

from datetime import timedelta

from trace_lite import roles, text
from trace_lite.codes import RING
from trace_lite.config import Config
from trace_lite.ledger import Ledger, Transfer
from trace_lite.schemes.base import Scheme, role_signal
from trace_lite.scoring import Signal


def find_rings(ledger: Ledger, config: Config) -> list[Scheme]:
    """Круги из трёх и более счетов. Каждая операция входит только в один круг."""
    schemes: list[Scheme] = []
    used: set[str] = set()
    for start in ledger.transfers:
        if start.id in used or not ledger.is_large(start, config):
            continue
        ring = _close_ring(start, ledger, config)
        if ring:
            used.update(item.id for item in ring)
            schemes.append(_describe(ring, config))
    return schemes


def _close_ring(start: Transfer, ledger: Ledger, config: Config) -> list[Transfer] | None:
    """Самый короткий путь, который возвращает деньги на счёт start.sender.

    Поиск в ширину: каждая операция просматривается один раз, поэтому большие файлы не тормозят.
    """
    limits = config.thresholds
    window = timedelta(hours=limits.ring_hours)
    paths = [[start]]
    seen = {start.id}
    for _ in range(limits.ring_max_steps - 1):
        longer = []
        for path in paths:
            last = path[-1]
            visited = {item.sender for item in path}
            for item in ledger.sent_after(last.receiver, last.time, window):
                keeps_sum = last.amount * limits.ring_keep <= item.amount <= last.amount
                if not keeps_sum or item.id in seen:
                    continue
                if item.receiver == start.sender and len(path) > 1:
                    return [*path, item]
                if item.receiver not in visited:
                    seen.add(item.id)
                    longer.append([*path, item])
        paths = longer
    return None


def _describe(ring: list[Transfer], config: Config) -> Scheme:
    first, last = ring[0], ring[-1]
    span = text.duration(last.time - first.time)
    sent = text.money(first.amount)
    returned = f"{text.money(last.amount)} ({text.percent(last.amount / first.amount)})"
    accounts = [item.sender for item in ring]
    circle = text.plural(len(accounts), "счёта", "счетов", "счетов")
    route = " → ".join([*accounts, first.sender])
    transfer_reason = f"Деньги вернулись отправителю: круг из {circle} за {span}, из {sent} вернулось {returned}"
    account_reason = (f"Участвует в круге из {circle}: со счёта {first.sender} ушло {sent}, "
                      f"за {span} вернулось {returned}")
    return Scheme(
        kind=RING,
        transfers=tuple(ring),
        sources=(first,),
        story=f"Со счёта {first.sender} ушло {sent}, через {span} на него вернулось {returned}: {route}.",
        roles=dict.fromkeys(accounts, roles.RING_MEMBER),
        transfer_signals={item.id: Signal(RING, config.weights.ring, transfer_reason) for item in ring},
        account_signals={
            account: role_signal(RING, roles.RING_MEMBER, account_reason, config) for account in accounts
        },
    )
