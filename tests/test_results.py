"""results.csv: формат, сверка перед сохранением и совпадение с интерфейсом."""

import subprocess
import sys

import pandas as pd
import pytest
from conftest import DEMO, ROOT

from trace_lite.results import ResultsError, check_results, results_csv


def test_saved_file_matches_the_analysis(demo):
    """Файл в корне репозитория посчитан этой же версией кода."""
    assert (ROOT / "results.csv").read_bytes() == results_csv(demo)


def test_format(demo):
    lines = results_csv(demo).decode().splitlines()
    assert lines[0] == "transaction_id,risk_score"
    assert len(lines) == 1001
    assert all(line.split(",")[1].isdigit() for line in lines[1:])
    assert [line.split(",")[0] for line in lines[1:]] == pd.read_csv(DEMO)["transaction_id"].tolist()


@pytest.mark.parametrize(("damage", "message"), [
    (lambda text: text.replace("risk_score", "score", 1), "две колонки"),
    (lambda text: text[:text.rindex("T")], "999 строк"),
    (lambda text: text.replace("T000002,", "T000001,", 1), "повторяются"),
    (lambda text: text.replace("T000002,", "T009999,", 1), "не совпадают"),
    (lambda text: text.replace("T000433,98", "T000433,", 1), "без пропусков"),
    (lambda text: text.replace("T000433,98", "T000433,980", 1), "от 0 до 100"),
    (lambda text: text.replace("T000433,98", "T000433,12", 1), "отличаются от оценок в интерфейсе"),
])
def test_wrong_file_is_not_saved(demo, damage, message):
    with pytest.raises(ResultsError, match=message):
        check_results(damage(results_csv(demo).decode()).encode(), demo)


def run(*arguments: object) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "trace_lite", *map(str, arguments)],
                          cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)


def test_command_writes_the_same_file(tmp_path):
    output = tmp_path / "results.csv"
    done = run(DEMO, "-o", output)
    assert done.returncode == 0, done.stderr
    assert output.read_bytes() == (ROOT / "results.csv").read_bytes()
    assert "Высокий риск, 70–100: 102" in done.stdout
    assert "Цепочка посредников" in done.stdout


def test_command_explains_a_broken_file(tmp_path):
    broken, output = tmp_path / "broken.csv", tmp_path / "results.csv"
    broken.write_text("a,b\n1,2\n", encoding="utf-8")
    done = run(broken, "-o", output)
    assert done.returncode == 1
    assert done.stderr.startswith("Ошибка: Не хватает колонок")
    assert "Traceback" not in done.stderr
    assert not output.exists()
