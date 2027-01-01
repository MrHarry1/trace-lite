"""Помощник: объясняет счёт простыми словами. Его ответ всегда черновик для аналитика.

В модель уходят посчитанные признаки и несколько операций счёта: сумма, время и оценка. Номера
счетов и операций заменяются на СЧЁТ-1, ОПЕРАЦИЯ-1 и возвращаются обратно уже в готовом тексте.
Без ключа работает объяснение по шаблону.
"""

from __future__ import annotations

import json
import os
import re

import anthropic

from trace_lite import roles, text
from trace_lite.advice import VICTIM_NOTE, account_advice
from trace_lite.analysis import Analysis
from trace_lite.ledger import Transfer

LABEL = "Черновик для аналитика"
MODEL = "claude-opus-5-6"
KEY_NAME = "ANTHROPIC_API_KEY"
TRANSFERS_IN_TEMPLATE = 4
TRANSFERS_FOR_MODEL = 8

RULES = """Ты помогаешь аналитику банка разобрать счёт. Тебе дают признаки, которые посчитала программа.
Напиши черновик на русском языке, простыми словами, четыре коротких абзаца:
1. Почему счёт попал в список: главная причина с числами.
2. На какие операции посмотреть. Называй номера операций из данных.
3. Что проверить в первую очередь.
4. Какое честное объяснение возможно.
Используй только переданные данные, ничего не додумывай. Не утверждай, что владелец виновен,
и не предлагай блокировать счёт: решение принимает человек. Без заголовков, списков и разметки."""


class AssistantError(RuntimeError):
    """Модель не ответила. Текст ошибки показывается пользователю."""


def explain(analysis: Analysis, account: str) -> str:
    """Объяснение без нейросети: собирается по шаблону из тех же признаков."""
    found, role = analysis.accounts[account], analysis.roles[account]
    paragraphs = [
        f"{account} получил оценку {found.score} из 100, роль в операциях: {role.lower()}. "
        f"Главная причина: {_sentence(found.reasons[0])}"
    ]
    transfers = _riskiest(analysis, account, TRANSFERS_IN_TEMPLATE)
    if transfers:
        listed = "; ".join(
            f"{item.id} от {text.moment(item.time)} на {text.money(item.amount)} "
            f"(оценка {analysis.transfers[item.id].score})" for item in transfers)
        paragraphs.append(f"Посмотреть операции: {listed}.")
    advice = account_advice(analysis, account)
    if role in roles.POSSIBLE_VICTIMS:
        paragraphs.append(VICTIM_NOTE)
    if advice:
        paragraphs += [f"Что проверить. {advice.check}", f"Возможно и честное объяснение. {advice.innocent}"]
    else:
        paragraphs.append("Счёт не входит ни в одну найденную схему, срочных действий не нужно.")
    return "\n\n".join(paragraphs)


def ask_claude(analysis: Analysis, account: str, api_key: str) -> str:
    """Просит модель написать черновик по обезличенным признакам."""
    content = json.dumps(_facts(analysis, account), ensure_ascii=False, indent=1)
    aliases = _aliases(analysis, account, content)
    facts = _hide(content, aliases)
    client = anthropic.Anthropic(api_key=api_key, timeout=90.0)
    try:
        answer = client.beta.messages.create(
            model=MODEL,
            max_tokens=16_000,
            system=RULES,
            messages=[{"role": "user", "content": f"Объясни этот счёт.\n\n{facts}"}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as error:
        raise AssistantError("Ключ не подошёл. Проверьте, что скопировали его целиком.") from error
    except anthropic.PermissionDeniedError as error:
        raise AssistantError("У этого ключа нет доступа к модели.") from error
    except anthropic.RateLimitError as error:
        raise AssistantError("Слишком много запросов. Попробуйте через минуту.") from error
    except anthropic.APIStatusError as error:
        raise AssistantError(f"Сервис ответил ошибкой {error.status_code}. Попробуйте позже.") from error
    except anthropic.APIConnectionError as error:
        raise AssistantError("Нет связи с сервисом. Проверьте интернет.") from error
    draft = "\n".join(block.text for block in answer.content if block.type == "text").strip()
    if answer.stop_reason == "refusal" or not draft:
        raise AssistantError("Модель не дала ответа. Используйте объяснение по шаблону.")
    return _reveal(draft, aliases)


def saved_key() -> str:
    """Ключ из переменной окружения, если он там есть."""
    return os.environ.get(KEY_NAME, "")


def _facts(analysis: Analysis, account: str) -> dict[str, object]:
    """Признаки счёта и его важные операции. Больше ничего в модель не передаётся."""
    found = analysis.accounts[account]
    return {
        "счёт": account,
        "оценка": found.score,
        "уровень": found.level,
        "роль": analysis.roles[account],
        "признаки": [
            {"название": signal.name, "баллы": points, "объяснение": signal.text}
            for signal, points in found.contributions()
        ],
        "схемы": [{"название": scheme.name, "описание": scheme.story} for scheme in analysis.schemes_of(account)[:4]],
        "операции": [
            {
                "номер": item.id,
                "время": text.moment(item.time),
                "направление": (
                    f"отправил на {item.receiver}" if item.sender == account else f"получил от {item.sender}"),
                "сумма": text.money(item.amount),
                "оценка": analysis.transfers[item.id].score,
            }
            for item in _riskiest(analysis, account, TRANSFERS_FOR_MODEL)
        ],
    }


def _riskiest(analysis: Analysis, account: str, count: int) -> list[Transfer]:
    """Операции счёта с самыми высокими оценками, не больше count. Расставлены по времени."""
    items = [*analysis.ledger.outgoing.get(account, []), *analysis.ledger.incoming.get(account, [])]
    risky = [item for item in items if analysis.transfers[item.id].score]
    risky.sort(key=lambda item: -analysis.transfers[item.id].score)
    return sorted(risky[:count], key=lambda item: item.time)


def _aliases(analysis: Analysis, account: str, content: str) -> dict[str, str]:
    """Условные имена для счетов и операций, которые есть в тексте. Нужный счёт всегда СЧЁТ-1."""
    accounts = [account, *(name for name in analysis.ledger.accounts if name != account and _quoted(name) in content)]
    items = [item.id for item in analysis.ledger.transfers if _quoted(item.id) in content]
    return {
        name: f"{word}-{number}" for word, names in (("ОПЕРАЦИЯ", items), ("СЧЁТ", accounts))
        for number, name in enumerate(names, start=1)
    }


def _quoted(name: str) -> str:
    """Как номер записан внутри JSON: кавычка и черта в нём экранируются."""
    return json.dumps(name, ensure_ascii=False)[1:-1]


def _hide(content: str, aliases: dict[str, str]) -> str:
    written = {_quoted(name): alias for name, alias in aliases.items()}
    pattern = "|".join(re.escape(name) for name in sorted(written, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", lambda match: written[match.group()], content)


def _reveal(content: str, aliases: dict[str, str]) -> str:
    names = {alias: name for name, alias in aliases.items()}
    return re.sub(r"(?:СЧЁТ|ОПЕРАЦИЯ)-\d+", lambda match: names.get(match.group(), match.group()), content)


def _sentence(content: str) -> str:
    """Причина как продолжение фразы: с маленькой буквы и с точкой в конце."""
    return content[:1].lower() + content[1:].rstrip(".") + "."
