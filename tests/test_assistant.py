"""Помощник: без ключа работает шаблон, а в модель не уходят номера счетов и операций."""

from types import SimpleNamespace

import anthropic
import pytest
from conftest import NOON

from trace_lite import assistant

MULE = "ACC0127"


class FakeClaude:
    """Подставная модель: запоминает запрос и отвечает заготовкой."""

    def __init__(self, text: str = "", stop_reason: str = "end_turn", error: Exception | None = None) -> None:
        self.request: dict = {}
        self._answer = SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=stop_reason)
        self._error = error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.request = request
        if self._error:
            raise self._error
        return self._answer


@pytest.fixture
def connect(monkeypatch):
    def replace(fake: FakeClaude) -> FakeClaude:
        monkeypatch.setattr(anthropic, "Anthropic", lambda **_: fake)
        return fake
    return replace


def test_template_names_operations_and_what_to_check(demo):
    draft = assistant.explain(demo, MULE)
    assert "87 из 100" in draft
    assert "T000433" in draft
    assert "T000435" in draft
    assert "Что проверить." in draft
    assert "честное объяснение" in draft


def test_template_never_misses_the_riskiest_operation(demo):
    for account, found in demo.accounts.items():
        if found.score < 70:
            continue
        mine = [*demo.ledger.outgoing.get(account, []), *demo.ledger.incoming.get(account, [])]
        scores = {item.id: demo.transfers[item.id].score for item in mine}
        draft = assistant.explain(demo, account)
        assert any(name in draft for name, score in scores.items() if score == max(scores.values())), account


def test_template_works_for_every_account(demo):
    for account in demo.accounts:
        draft = assistant.explain(demo, account).lower()
        assert account.lower() in draft
        assert not any(word in draft for word in ("виновен", "виновный", "мошенник", "заблокир"))


def test_model_gets_no_account_or_operation_numbers(demo, connect):
    fake = connect(FakeClaude("СЧЁТ-1 получил деньги, посмотрите ОПЕРАЦИЯ-1."))
    draft = assistant.ask_claude(demo, MULE, "ключ")
    sent = fake.request["messages"][0]["content"]
    assert "ACC" not in sent
    assert "T000" not in sent
    assert "СЧЁТ-1" in sent
    assert "ОПЕРАЦИЯ-1" in sent
    assert draft == f"{MULE} получил деньги, посмотрите T000433."


def test_quote_in_a_name_does_not_give_it_away(book, connect):
    name = 'Счёт "Весна"'
    for k in range(4):
        book.pay(NOON.replace(hour=1, minute=5 * k), name, f"P{k:02}", 30_000)
    fake = connect(FakeClaude("СЧЁТ-1 отправил серию."))
    assert assistant.ask_claude(book.analyze(), name, "ключ") == f"{name} отправил серию."
    assert "Весна" not in fake.request["messages"][0]["content"]


def test_similar_account_names_are_not_mixed_up():
    aliases = {"A1": "СЧЁТ-1", "A10": "СЧЁТ-2"}
    hidden = assistant._hide("A1 → A10, A100", aliases)
    assert hidden == "СЧЁТ-1 → СЧЁТ-2, A100"
    assert assistant._reveal(hidden, aliases) == "A1 → A10, A100"


@pytest.mark.parametrize("fake", [
    FakeClaude("Не могу помочь.", stop_reason="refusal"),
    FakeClaude(""),
    FakeClaude(error=anthropic.APIConnectionError(request=None)),
])
def test_model_problem_becomes_a_clear_message(demo, connect, fake):
    connect(fake)
    with pytest.raises(assistant.AssistantError, match="[А-я]"):
        assistant.ask_claude(demo, MULE, "ключ")
