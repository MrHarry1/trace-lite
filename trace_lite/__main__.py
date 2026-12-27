"""Команда ``python -m trace_lite``: считает оценки и сохраняет results.csv.

    python -m trace_lite                             демо-файл, результат в results.csv
    python -m trace_lite мой_файл.csv -o оценки.csv  любой другой файл
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from trace_lite import CsvError, analyze, load_transactions, text
from trace_lite.analysis import Analysis
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.loading import Loaded
from trace_lite.results import ResultsError, results_csv

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    """Возвращает 0, если results.csv сохранён, и 1, если файл прочитать не удалось."""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m trace_lite", description="Оценка риска транзакций")
    parser.add_argument("file", nargs="?", default=ROOT / "data" / "transactions.csv", help="CSV с транзакциями")
    parser.add_argument("-o", "--output", default=ROOT / "results.csv", type=Path, help="куда сохранить оценки")
    options = parser.parse_args()

    try:
        loaded = load_transactions(options.file)
        analysis = analyze(loaded.transactions)
        content = results_csv(analysis)
        options.output.write_bytes(content)
    except (CsvError, ResultsError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"Ошибка: не удалось сохранить {options.output}: {error.strerror}.", file=sys.stderr)
        return 1

    print(_summary(loaded, analysis))
    print(f"\nСохранено: {options.output}, строк: {len(analysis.transfers)}. "
          "Номера и оценки сверены с операциями.")
    return 0


def _summary(loaded: Loaded, analysis: Analysis) -> str:
    table = analysis.transactions
    share = {level: (table["risk_level"] == level).sum() for level in (HIGH, MEDIUM, LOW)}
    lines = [
        f"Операций: {text.number(len(table))}, счетов: {text.number(len(analysis.accounts))}, "
        f"сумма: {text.money(table['amount'].sum())}",
        f"Период: {text.moment(table['timestamp'].min())} – {text.moment(table['timestamp'].max())}",
    ]
    if len(loaded.problems):
        lines.append(f"Пропущено строк с ошибками: {len(loaded.problems)}")
    lines += [
        "",
        f"Высокий риск, 70–100: {share[HIGH]} ({text.percent(share[HIGH] / len(table))})",
        f"Средний риск, 40–69:  {share[MEDIUM]} ({text.percent(share[MEDIUM] / len(table))})",
        f"Низкий риск, 0–39:    {share[LOW]} ({text.percent(share[LOW] / len(table))})",
        "",
        "Что проверить, по порядку:",
    ]
    for scheme in analysis.schemes:
        lines.append(f"{analysis.riskiest(scheme).score:>4}  {scheme.name}. {scheme.story}")
    return "\n".join(lines).replace(text.NBSP, " ")


if __name__ == "__main__":
    sys.exit(main())
