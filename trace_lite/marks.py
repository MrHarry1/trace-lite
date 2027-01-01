"""Отметки аналитика: что он решил проверить. Хранятся на этом компьютере и переживают перезапуск.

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
                           datetime.fromisoformat(mark["time"]))
                for item, mark in saved.items()
            }
        except FileNotFoundError:
            return {}
        except OSError as error:
            raise MarksError(f"Не удалось прочитать отметки из {self.path}.") from error
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise MarksError(f"Файл с отметками испорчен: {self.path}. Удалите его, и список начнётся заново.") \
                from error

    def change(self, item: str, mark: Mark | None) -> dict[str, Mark]:
        """Ставит отметку, а без неё снимает прежнюю. Возвращает новый список.

        Перед записью список читается заново: его могли изменить в соседней вкладке.
        """
        with _changing:
            marks = self.load()
            marks.pop(item, None)
            if mark:
                marks[item] = mark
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
            raise MarksError(f"Не удалось сохранить отметки в {self.path.parent}. "
                             "Они видны на экране, но после перезапуска пропадут.") from error
