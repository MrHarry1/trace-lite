"""Отметки аналитика: что он решил проверить и чем проверка кончилась. Хранятся на этом компьютере.

Итог оценку не меняет: она считается по правилам и одинакова у всех. Но по итогам видно, сколько тревог
на настоящих данных оказались верными.

У каждого набора операций свой список. Узнаём его по самим операциям, поэтому другое имя файла,
кодировка или порядок строк отметкам не мешают. Если изменилась хоть одна операция, это уже другие данные.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from threading import Lock

import pandas as pd

CONFIRMED, CLEARED = "подтвердилось", "не подтвердилось"  # чем кончилась проверка
ONLY_ON_SCREEN = "Пока новые отметки видны только на экране и после перезапуска пропадут."

_changing = Lock()  # вкладки браузера работают в одной программе и не должны писать одновременно


class MarksError(RuntimeError):
    """Отметки не удалось прочитать или сохранить. Текст ошибки показывается пользователю."""


@dataclass(frozen=True)
class Mark:
    """Отметка «проверить»: что отмечено, с какой оценкой, почему и когда."""

    kind: str  # дело, счёт или операция
    score: int
    reason: str
    time: datetime
    outcome: str = ""  # пусто, пока проверка не закончена


def apply(marks: Mapping[str, Mark], changes: Mapping[str, Mark | None]) -> dict[str, Mark]:
    """Список отметок после изменений. Изменённая отметка остаётся на своём месте."""
    return {item: mark for item, mark in {**marks, **changes}.items() if mark}


class MarkBook:
    """Список отметок к одному набору операций."""

    def __init__(self, folder: Path, transactions: pd.DataFrame) -> None:
        rows = transactions.sort_values("transaction_id").to_csv(index=False)
        self.path = folder / f"{sha256(rows.encode()).hexdigest()[:16]}.json"

    def load(self) -> dict[str, Mark]:
        """Отметки с прошлого раза: номер дела, счёта или операции и сама отметка."""
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            return {
                item: Mark(str(mark["kind"]), int(mark["score"]), str(mark["reason"]),
                           datetime.fromisoformat(mark["time"]), str(mark.get("outcome", "")))
                for item, mark in saved.items()
            }
        except FileNotFoundError:
            return {}
        except OSError as error:
            raise MarksError(f"Не удалось прочитать отметки из {self.path}. {ONLY_ON_SCREEN}") from error
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise MarksError(f"Файл с отметками испорчен: {self.path}. Удалите его, и список начнётся заново. "
                             f"{ONLY_ON_SCREEN}") from error

    def change(self, changes: Mapping[str, Mark | None]) -> dict[str, Mark]:
        """Ставит отметки, а вместо None снимает прежние. Возвращает новый список.

        Перед записью список читается заново: его могли изменить в соседней вкладке.
        """
        with _changing:
            marks = apply(self.load(), changes)
            self._save(marks)
        return marks

    def _save(self, marks: Mapping[str, Mark]) -> None:
        """Сначала пишем рядом, потом подменяем: если программа прервётся, прежний список уцелеет."""
        content = json.dumps(
            {item: asdict(mark) | {"time": mark.time.isoformat()} for item, mark in marks.items()},
            ensure_ascii=False, indent=1)
        draft = self.path.with_suffix(".new")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            draft.write_text(content, encoding="utf-8")
            draft.replace(self.path)
        except OSError as error:
            raise MarksError(f"Не удалось сохранить отметки в {self.path.parent}. {ONLY_ON_SCREEN}") from error
