"""Оценка счёта: его роли в схемах и самая рискованная операция вне этих схем."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from trace_lite import roles, text
from trace_lite.codes import NEW_ACCOUNT, OWN_TRANSFER
from trace_lite.config import LEVEL_HIGH, LEVEL_MEDIUM, Config
from trace_lite.ledger import Ledger
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme
from trace_lite.scoring import Assessment, Signal, assess


class AccountRisk:
    """Собирает доказательства по каждому счёту и превращает их в оценку и роль."""

    def __init__(
        self, ledger: Ledger, profiles: dict[str, Profile], schemes: Sequence[Scheme],
        transfers: dict[str, Assessment], config: Config,
    ) -> None:
        self._ledger = ledger
        self._profiles = profiles
        self._schemes = sorted(schemes, key=lambda scheme: scheme.started)
        self._transfers = transfers
        self._config = config
        self._by_account: dict[str, list[Scheme]] = defaultdict(list)
        self._explained: set[str] = set()  # операции, которые уже объяснены ролью отправителя
        self._role_in: dict[str, str] = {}  # роль отправителя, если схема не дала признак счёту
        for scheme in self._schemes:
            for account in scheme.account_signals:
                self._by_account[account].append(scheme)
            for item in scheme.transfers:
                if item.sender in scheme.account_signals:
                    self._explained.add(item.id)
                elif item.sender in scheme.roles:
                    self._role_in[item.id] = scheme.roles[item.sender]

    def assess(self, account: str) -> tuple[Assessment, str]:
        """Оценка счёта и его главная роль."""
        evidence = [
            (scheme.account_signals[account], scheme.roles[account]) for scheme in self._by_account[account]
        ]
        evidence += self._riskiest_transfer(account, is_alone=not evidence)
        evidence += self._recently_opened(account)
        evidence.sort(key=lambda pair: -pair[0].weight)
        signals = [signal for signal, _ in evidence]
        return assess(signals, self._calm_reason(account)), self._main_role(account, evidence)

    def _riskiest_transfer(self, account: str, is_alone: bool) -> list[tuple[Signal, str]]:
        """Самая рискованная операция счёта, которую ещё не объяснила его роль в схеме."""
        own = [item for item in self._ledger.outgoing.get(account, []) if item.id not in self._explained]
        if not own:
            return []
        riskiest = max(own, key=lambda item: self._transfers[item.id].score)
        found = self._transfers[riskiest.id]
        if found.score < LEVEL_MEDIUM and not (is_alone and found.score):
            return []
        reason = f"Операция {riskiest.id} с оценкой {found.score}. {found.reasons[0]}"
        signal = Signal(OWN_TRANSFER, found.score / 100, reason, is_supporting=found.score < LEVEL_HIGH)
        return [(signal, self._role_in.get(riskiest.id, roles.ORDINARY))]

    def _recently_opened(self, account: str) -> list[tuple[Signal, str]]:
        """Счёт открыли незадолго до схемы, в которой он участвует."""
        if not self._by_account[account]:
            return []
        started = self._by_account[account][0].started
        age = self._profiles[account].age_on(started.date())
        if age is None or not 0 <= age <= self._config.thresholds.new_account_days:
            return []
        reason = f"Счёт открыт за {text.plural(age, 'день', 'дня', 'дней')} до этих операций"
        return [(Signal(NEW_ACCOUNT, self._config.weights.new_account, reason, is_supporting=True), roles.ORDINARY)]

    def _main_role(self, account: str, evidence: list[tuple[Signal, str]]) -> str:
        """Роль из самого весомого признака, а без признаков обычное занятие счёта."""
        in_schemes = [role for _, role in evidence if role != roles.ORDINARY]
        if in_schemes:
            return in_schemes[0]
        if self._profiles[account].is_merchant:
            return roles.MERCHANT
        return roles.EMPLOYER if self._profiles[account].is_payroll else roles.ORDINARY

    def _calm_reason(self, account: str) -> str:
        """Причина низкой оценки счёта."""
        profile = self._profiles[account]
        if profile.is_merchant:
            payers = text.plural(profile.payers, "плательщик", "плательщика", "плательщиков")
            return f"Похоже на магазин или сервис: {payers}, деньги дальше не уходят"
        if profile.is_payroll:
            return "Похоже на работодателя: днём рассылает деньги многим получателям"
        count = len(self._ledger.outgoing.get(account, [])) + len(self._ledger.incoming.get(account, []))
        return f"Обычная активность: {text.plural(count, 'операция', 'операции', 'операций')}, признаков риска нет"
