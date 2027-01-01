"""Обучает второе мнение: модель, которая не знает наших правил.

Учится на выдуманных месяцах 1–20 и на тех же месяцах, разрезанных на короткие файлы: так она видит и длинную
историю счёта, и её отсутствие. Проверяется на месяцах 101–120, которых не видела. Обученные деревья
записывает в trace_lite/opinion.json.

    pip install -r requirements-dev.txt
    python -m research.train
"""

from __future__ import annotations

import json

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier

from research.compare import DEMO
from trace_lite import analyze, load_transactions, text
from trace_lite.ledger import Ledger
from trace_lite.opinion import FEATURES, MODEL, table
from trace_lite.quality import Labelled, compare_opinions, generate
from trace_lite.quality.synthetic import DAYS

TRAIN_MONTHS = range(1, 21)
LENGTHS = (DAYS, 14, 7, 3, 1)  # сколько дней в файле
SETTINGS = {"n_estimators": 100, "max_depth": 5, "learning_rate": 0.1, "min_samples_leaf": 10, "subsample": 0.7}


def examples(file: Labelled) -> tuple[np.ndarray, np.ndarray]:
    """Признаки операций файла и правильные ответы."""
    ledger = Ledger(file.transactions)
    return table(ledger), np.array([item.id in file.suspicious for item in ledger.transfers])


def fit() -> GradientBoostingClassifier:
    """Учит сто небольших деревьев: каждое исправляет ошибки предыдущих."""
    files = [part for seed in TRAIN_MONTHS for days in LENGTHS for part in generate(seed).cut(days)]
    rows, answers = (np.concatenate(part) for part in zip(*map(examples, files), strict=True))
    return GradientBoostingClassifier(random_state=7, **SETTINGS).fit(rows, answers)


def as_text(trained: GradientBoostingClassifier) -> str:
    """Записывает модель числами: у каждого узла признак, граница, два следующих узла и ответ."""
    share = trained.init_.class_prior_[1]
    trees = []
    for (estimator,) in trained.estimators_:
        tree, is_leaf = estimator.tree_, estimator.tree_.children_left < 0
        trees.append([
            np.where(is_leaf, -1, tree.feature).tolist(),
            _short(np.where(is_leaf, 0, tree.threshold)),
            tree.children_left.tolist(),
            tree.children_right.tolist(),
            _short(np.where(is_leaf, trained.learning_rate * tree.value[:, 0, 0], 0)),
        ])
    return json.dumps({
        "start": round(float(np.log(share / (1 - share))), 6),
        "importance": dict(zip(FEATURES, _short(trained.feature_importances_), strict=True)),
        "trees": trees,
    }, ensure_ascii=False, separators=(",", ":"))


def _short(values: np.ndarray) -> list[float]:
    """Семи значащих цифр хватает: столько же хранит сама модель."""
    return [float(f"{value:.7g}") for value in values]


def main() -> None:
    """Обучает, записывает и показывает, что получилось."""
    MODEL.write_text(as_text(fit()) + "\n", encoding="utf-8")
    print("Месяцы 101–120 целиком и разрезанные на короткие файлы\n")
    print("дней в файле  " + "".join(f"{name:>18}" for name in (
        "правила", "модель согласна", "сомневается", "только модель", "одна модель")))
    for days in LENGTHS:
        checked = compare_opinions(days=days)
        cells = [f"{tally.right}/{tally.alarms} {text.percent(tally.share)}"
                 for tally in (checked.rules, checked.agreed, checked.doubted, checked.extra)]
        cells.append(f"{text.percent(checked.model.share)} и {text.percent(checked.model.right / checked.suspicious)}")
        print(f"{days:<14}" + "".join(f"{cell:>18}" for cell in cells))
    print("\nВ клетках: сколько тревог верны из скольких. Одна модель: сколько тревог верны и сколько "
          "подозрительных операций найдено")
    opinion = analyze(load_transactions(DEMO).transactions).opinion
    print(f"Демо-файл: сомневается в {len(opinion.doubts)} тревогах из 102, сама подозревает ещё {len(opinion.extra)}")


if __name__ == "__main__":
    main()
