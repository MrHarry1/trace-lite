"""Файл results.csv. Одна функция на всех: её вызывают и команда, и кнопка в интерфейсе."""

from __future__ import annotations

import io

import pandas as pd

from trace_lite.analysis import Analysis

COLUMNS = ["transaction_id", "risk_score"]


class ResultsError(ValueError):
    """Выгрузка не прошла проверку, файл сохранять нельзя."""


def results_csv(analysis: Analysis) -> bytes:
    """Содержимое results.csv. Перед выдачей файл перечитывается и сверяется с операциями."""
    content = analysis.transactions[COLUMNS].to_csv(index=False, lineterminator="\n").encode("utf-8")
    check_results(content, analysis)
    return content


def check_results(content: bytes, analysis: Analysis) -> None:
    """Сверяет готовый файл с операциями: колонки, число строк, номера и оценки."""
    table = pd.read_csv(io.BytesIO(content), dtype={"transaction_id": str}, keep_default_na=False)
    expected = analysis.transfers
    if list(table.columns) != COLUMNS:
        raise ResultsError(f"Нужны ровно две колонки: {', '.join(COLUMNS)}.")
    if len(table) != len(expected):
        raise ResultsError(f"В выгрузке {len(table)} строк, а операций {len(expected)}.")
    if table["transaction_id"].duplicated().any():
        raise ResultsError("Номера операций в выгрузке повторяются.")
    if set(table["transaction_id"]) != set(expected):
        raise ResultsError("Номера операций в выгрузке не совпадают с загруженным файлом.")
    if not pd.api.types.is_integer_dtype(table["risk_score"]):
        raise ResultsError("Оценка должна быть целым числом без пропусков.")
    if not table["risk_score"].between(0, 100).all():
        raise ResultsError("Оценка должна быть от 0 до 100.")
    if any(expected[item].score != score for item, score in zip(table["transaction_id"], table["risk_score"])):
        raise ResultsError("Оценки в выгрузке отличаются от оценок в интерфейсе.")
