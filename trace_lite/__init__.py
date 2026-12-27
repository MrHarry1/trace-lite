"""TRACE Lite: помощник аналитика, который ищет подозрительные переводы и цепочки посредников.

Главная точка входа: ``analyze(transactions)``. Из её результата строятся
и интерфейс, и файл results.csv, поэтому оценки в них всегда совпадают.
"""

from trace_lite.analysis import Analysis, analyze
from trace_lite.loading import CsvError, load_transactions

__all__ = ["Analysis", "CsvError", "analyze", "load_transactions"]
