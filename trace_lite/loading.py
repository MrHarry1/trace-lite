"""Чтение и проверка CSV с транзакциями.

Правило простое: файл либо читается целиком, либо пользователь видит понятную причину.
Отдельные битые строки не мешают работе: они откладываются в список с объяснением.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from trace_lite.cities import city_name

COLUMNS = {
    "transaction_id": "номер операции",
    "timestamp": "дата и время",
    "sender_account": "счёт отправителя",
    "receiver_account": "счёт получателя",
    "amount": "сумма в тенге",
    "channel": "канал операции",
    "city": "город операции",
    "sender_account_age_days": "возраст счёта отправителя в днях",
}

UNKNOWN = "не указан"
MAX_ROWS = 100_000
MAX_AGE_DAYS = 36_500  # сто лет: больший возраст счёта считаем опечаткой

DATE_FORMATS = (
    "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
)
ISO_DATE = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
TIME_ZONE = r"(:\d{2}(?:\.\d+)?)\s*(?:Z|[+-]\d{2}(?::?\d{2})?)$"


class CsvError(ValueError):
    """Файл нельзя прочитать. Текст ошибки показывается пользователю как есть."""


@dataclass(frozen=True)
class Loaded:
    """Результат загрузки: чистые операции и список пропущенных строк."""

    transactions: pd.DataFrame
    problems: pd.DataFrame  # колонки: строка, операция, причина

    @property
    def total_rows(self) -> int:
        return len(self.transactions) + len(self.problems)


def load_transactions(source: str | Path | bytes) -> Loaded:
    """Читает CSV из пути или содержимого файла и проверяет каждую строку."""
    raw = source if isinstance(source, bytes) else _read_file(Path(source))
    rows, too_long = _split_rows(_decode(raw))
    table = _check_columns(rows)
    return _check_rows(table, too_long)


def _read_file(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as error:
        raise CsvError(f"Файл {path} не найден.") from error
    except OSError as error:
        raise CsvError(
            f"Не удалось открыть {path}. Проверьте, что это файл и он не занят другой программой.") from error


def _decode(raw: bytes) -> str:
    """Подбирает кодировку: UTF-8, UTF-16 или Windows-1251 (так сохраняет Excel)."""
    if not raw.strip():
        raise CsvError("Файл пустой. Выберите CSV с транзакциями.")
    if raw.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
        raise CsvError("Это файл Excel, а не CSV. В Excel выберите «Сохранить как», формат CSV UTF-8.")
    encodings = ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1251")
    for encoding in encodings:
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise CsvError("Файл не похож на текстовый CSV. Проверьте, что выбрали нужный файл.")


def _split_rows(text: str) -> tuple[pd.DataFrame, list[int]]:
    """Делит текст на ячейки. Разделитель определяется по строке заголовков."""
    header = next((line for line in text.splitlines() if line.strip()), "")
    separator = max(",;\t|", key=header.count)
    cells = [
        (line, [cell.strip() for cell in row])
        for line, row in _read_rows(text, separator) if any(cell.strip() for cell in row)
    ]
    if not cells:
        raise CsvError("Файл пустой: в нём только разделители. Выберите CSV с транзакциями.")

    names = [name.lower().replace(" ", "_") for name in cells[0][1]]
    body = cells[1:]
    width = len(names)
    too_long = [line for line, row in body if any(row[width:])]  # пустые ячейки в конце не мешают
    table = pd.DataFrame(
        [row[:width] + [""] * (width - len(row)) for _, row in body], columns=names, dtype=object
    )
    table.index = [line for line, _ in body]
    return table, too_long


def _read_rows(text: str, separator: str) -> list[tuple[int, list[str]]]:
    """Номера строк и их ячейки. Незакрытая кавычка портит одну строку, а не весь остаток файла."""
    try:
        reader = csv.reader(io.StringIO(text), delimiter=separator)
        rows = [(reader.line_num, row) for row in reader]
    except csv.Error:
        rows = []
    if rows and not any("\n" in cell for _, row in rows for cell in row):
        return rows
    one_by_one = [
        (number, line.rstrip("\r\n").replace('"', "").split(separator))
        for number, line in enumerate(io.StringIO(text), start=1)
    ]
    width = next((len(row) for _, row in one_by_one if any(row)), 0)  # ширина строки заголовков
    return max(rows, one_by_one, key=lambda found: sum(len(row) == width for _, row in found))


def _check_columns(table: pd.DataFrame) -> pd.DataFrame:
    missing = [name for name in COLUMNS if name not in table.columns]
    if missing:
        needed = ", ".join(f"{name} ({COLUMNS[name]})" for name in missing)
        found = ", ".join(name for name in table.columns if name) or "ни одной"
        raise CsvError(f"Не хватает колонок: {needed}. В файле найдены: {found}.")
    repeated = [name for name in COLUMNS if list(table.columns).count(name) > 1]
    if repeated:
        raise CsvError(f"Колонка повторяется в заголовке: {', '.join(repeated)}.")
    if table.empty:
        raise CsvError("В файле есть заголовки, но нет ни одной операции.")
    if len(table) > MAX_ROWS:
        raise CsvError(f"В файле больше {MAX_ROWS} операций. Разделите его на части.")
    return table[list(COLUMNS)]


def _check_rows(table: pd.DataFrame, too_long: list[int]) -> Loaded:
    """Проверяет значения и откладывает строки, которые нельзя оценить."""
    clean = pd.DataFrame(index=table.index)
    clean["transaction_id"] = table["transaction_id"].astype(str)
    clean["timestamp"] = _parse_dates(table["timestamp"])
    clean["sender_account"] = table["sender_account"].astype(str)
    clean["receiver_account"] = table["receiver_account"].astype(str)
    clean["amount"] = table["amount"].map(_parse_amount).astype(float)
    clean["channel"] = table["channel"].astype(str).str.lower().replace("", UNKNOWN)
    clean["city"] = table["city"].astype(str).replace("", UNKNOWN).map(city_name)
    age = pd.to_numeric(table["sender_account_age_days"], errors="coerce")
    clean["sender_account_age_days"] = age.where(age.between(0, MAX_AGE_DAYS)).astype(float)

    checks = {
        "лишние ячейки в строке": clean.index.isin(too_long),
        "нет номера операции": clean["transaction_id"] == "",
        "номер операции повторяется": clean["transaction_id"].duplicated() & (clean["transaction_id"] != ""),
        "не распознаны дата и время": clean["timestamp"].isna(),
        "сумма не число или не больше нуля": ~(clean["amount"] > 0),
        "нет счёта отправителя": clean["sender_account"] == "",
        "нет счёта получателя": clean["receiver_account"] == "",
        "отправитель и получатель совпадают":
            (clean["sender_account"] == clean["receiver_account"]) & (clean["sender_account"] != ""),
    }
    failed = pd.DataFrame(checks, index=clean.index)
    bad = failed.any(axis=1)
    reasons = failed[bad].apply(lambda row: ", ".join(row.index[row]), axis=1) if bad.any() else []
    problems = pd.DataFrame({
        "строка": clean.index[bad],
        "операция": clean.loc[bad, "transaction_id"].to_numpy(),
        "причина": list(reasons),
    })

    good = clean[~bad]
    if good.empty:
        raise CsvError(
            f"Ни одну из {len(clean)} строк не удалось прочитать. Первая причина: {problems['причина'].iloc[0]}."
        )
    return Loaded(good.reset_index(drop=True), problems.reset_index(drop=True))


def _parse_dates(values: pd.Series) -> pd.Series:
    """Понимает ISO (2026-11-14 03:12:45) и привычную запись 14.11.2026 03:12.

    Часовой пояс отбрасывается: для признака «ночь» важно местное время операции.
    Дата без времени не подходит: по ней нельзя проверить ни ночь, ни паузы между переводами.
    Английский Excel пишет месяц впереди: 11/14/2026. Порядок узнаём по всему столбцу.
    """
    local = values.astype(str).str.replace(TIME_ZONE, r"\1", regex=True)
    parsed = pd.to_datetime(local.where(local.str.fullmatch(ISO_DATE)), format="ISO8601", errors="coerce")
    first_two = local.str.extract(r"^(\d{1,2})/(\d{1,2})/\d{4}").astype(float)
    is_month_first = (first_two[1] > 12).any() and not (first_two[0] > 12).any()
    for date_format in DATE_FORMATS:
        if not parsed.isna().any():
            break
        if is_month_first:
            date_format = date_format.replace("%d/%m/", "%m/%d/")
        parsed = parsed.fillna(pd.to_datetime(local, format=date_format, errors="coerce"))
    return parsed.where(parsed.dt.year.between(2000, 2100))


def _parse_amount(value: str) -> float | None:
    """Понимает 49900, 49 900, 49 900,50 и 49,900.50. Всё остальное считается ошибкой."""
    text = re.sub(r"[\s\u00a0\u202f₸]|тг\.?|kzt", "", value.lower())
    if "," in text and ("." in text or re.fullmatch(r"\d{1,3}(,\d{3})+", text)):
        text = text.replace(",", "") if text.rfind(".") > text.rfind(",") or "." not in text \
            else text.replace(".", "").replace(",", ".")
    text = text.replace(",", ".")
    return float(text) if re.fullmatch(r"\d{1,15}(\.\d+)?", text) else None
