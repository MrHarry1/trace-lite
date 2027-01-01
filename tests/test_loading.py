"""Загрузка: любой файл либо читается, либо даёт понятную причину."""

from random import Random

import pytest
from conftest import DEMO

from trace_lite import CsvError, analyze, load_transactions, loading

HEADER = "transaction_id,timestamp,sender_account,receiver_account,amount,channel,city,sender_account_age_days"
ROW = "T1,2026-11-14 03:12:45,A1,A2,49900,mobile,Актобе,388"


def test_demo_file_is_read_completely():
    loaded = load_transactions(DEMO)
    assert len(loaded.transactions) == 1000
    assert loaded.problems.empty


@pytest.mark.parametrize(("content", "message"), [
    (b"", "пустой"),
    (b" \n\n \n", "пустой"),
    (b",,,\n,,,\n", "только разделители"),
    (b'\n"\n"\n', "только разделители|Не хватает колонок"),
    (b"PK\x03\x04" + bytes(range(256)), "файл Excel"),
    (b"\x00\x01\x02\x03" * 50, "не похож на текстовый CSV"),
    (HEADER.encode(), "нет ни одной операции"),
    ("привет, это не таблица".encode(), "Не хватает колонок"),
    (HEADER.replace(",amount", "").encode() + b"\n" + ROW.encode(), "Не хватает колонок: amount"),
    (HEADER.replace("city", "amount").encode() + b"\n" + ROW.encode(), "city"),
    (f"{HEADER},amount\n{ROW},5".encode(), "повторяется в заголовке: amount"),
    (f"{HEADER}\n{ROW.replace('49900', 'много')}".encode(), "сумма не число"),
])
def test_unreadable_file_gives_a_clear_reason(content, message):
    with pytest.raises(CsvError, match=message):
        load_transactions(content)


def test_missing_file_and_folder_give_a_clear_reason(tmp_path):
    with pytest.raises(CsvError, match="не найден"):
        load_transactions(tmp_path / "нет.csv")
    with pytest.raises(CsvError, match="Не удалось открыть"):
        load_transactions(tmp_path)


def test_too_long_file_is_refused(monkeypatch):
    monkeypatch.setattr(loading, "MAX_ROWS", 2)
    with pytest.raises(CsvError, match="больше 2 операций"):
        load_transactions("\n".join([HEADER, *[ROW] * 3]).encode())


@pytest.mark.parametrize("separator", [",", ";", "\t", "|"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1251", "utf-16"])
def test_separators_and_encodings(separator, encoding):
    content = f"{HEADER}\r\n{ROW}\r\n".replace(",", separator).encode(encoding)
    row = load_transactions(content).transactions.iloc[0]
    assert (row["amount"], row["city"], row["sender_account_age_days"]) == (49_900, "Актобе", 388)


def test_other_order_extra_columns_and_header_style():
    header = ("City;AMOUNT;Transaction ID;timestamp;sender_account;receiver_account;channel;"
              "sender_account_age_days;comment")
    row = load_transactions(f"{header}\nАктобе;5000;T1;2026-11-14 03:12;A1;A2;Mobile;10;за обед".encode()).transactions
    assert list(row.columns) == HEADER.split(",")
    assert row.iloc[0]["channel"] == "mobile"


@pytest.mark.parametrize(("written", "amount"), [
    ("49900", 49_900), ("49900.50", 49_900.5), ("49 900,50", 49_900.5), ("49\u00a0900 ₸", 49_900),
    ("49,900.50", 49_900.5), ("49.900,50", 49_900.5), ("1,250,000", 1_250_000),
])
def test_amounts_are_read_as_people_write_them(written, amount):
    content = f"{HEADER}\n{ROW.replace('49900', chr(34) + written + chr(34))}".encode()
    assert load_transactions(content).transactions.iloc[0]["amount"] == amount


@pytest.mark.parametrize("written", [
    "2026-11-14 03:12:00", "2026-11-14T03:12:00", "2026-11-14T03:12:00+05:00", "2026-11-14 03:12:00+05",
    "2026-11-14T03:12:00Z", "2026-11-14 03:12",
    "14.11.2026 03:12", "14/11/2026 03:12:00", "2026/11/14 03:12",
])
def test_dates_keep_local_time(written):
    loaded = load_transactions(f"{HEADER}\n{ROW.replace('2026-11-14 03:12:45', written)}".encode())
    assert str(loaded.transactions.iloc[0]["timestamp"]) == "2026-11-14 03:12:00"


def test_english_excel_writes_the_month_first():
    """Месяц узнаём по всему столбцу: строка 11/14 подсказывает, как читать строку 11/2."""
    rows = [ROW.replace("T1", f"T{number}").replace("2026-11-14 03:12:45", written)
            for number, written in enumerate(("11/2/2026 0:25", "11/14/2026 3:12"))]
    times = load_transactions("\n".join([HEADER, *rows]).encode()).transactions["timestamp"]
    assert [str(time) for time in times] == ["2026-11-02 00:25:00", "2026-11-14 03:12:00"]


@pytest.mark.parametrize("written", ["Алматы", "алматы", " г. Алматы", "Almaty", "ALMATY", "Алма-Ата"])
def test_city_may_be_written_in_different_ways(written):
    loaded = load_transactions(f"{HEADER}\n{ROW.replace('Актобе', written)}".encode())
    assert loaded.transactions.iloc[0]["city"] == "Алматы"


def test_unknown_city_stays_as_it_is():
    loaded = load_transactions(f"{HEADER}\n{ROW.replace('Актобе', 'Париж')}".encode())
    assert loaded.transactions.iloc[0]["city"] == "Париж"


def test_empty_cells_at_the_end_of_a_row_do_no_harm():
    loaded = load_transactions(f"{HEADER}\n{ROW},,\n".encode())
    assert len(loaded.transactions) == 1
    assert loaded.problems.empty


@pytest.mark.parametrize(("row", "reason"), [
    (",2026-11-14 03:12,A1,A2,5000,mobile,Актобе,10", "нет номера операции"),
    (ROW, "номер операции повторяется"),
    ("T2,31.02.2026 25:61,A1,A2,5000,mobile,Актобе,10", "не распознаны дата и время"),
    ("T2,2026-11-14,A1,A2,5000,mobile,Актобе,10", "не распознаны дата и время"),
    ("T2,2026-11-14 03:12-7,A1,A2,5000,mobile,Актобе,10", "не распознаны дата и время"),
    ("T2,2026-11-14 03:12,A1,A2,,mobile,Актобе,10", "сумма не число или не больше нуля"),
    ("T2,2026-11-14 03:12,A1,A2,-5000,mobile,Актобе,10", "сумма не число или не больше нуля"),
    (f"T2,2026-11-14 03:12,A1,A2,{'9' * 400},mobile,Актобе,10", "сумма не число или не больше нуля"),
    ("T2,2026-11-14 03:12,,A2,5000,mobile,Актобе,10", "нет счёта отправителя"),
    ("T2,2026-11-14 03:12,A1,,5000,mobile,Актобе,10", "нет счёта получателя"),
    ("T2,2026-11-14 03:12,A1,A1,5000,mobile,Актобе,10", "отправитель и получатель совпадают"),
    ("T2,2026-11-14 03:12,A1,A2,5,000,mobile,Актобе,10", "лишние ячейки в строке"),
])
def test_bad_row_is_set_aside_and_the_rest_is_read(row, reason):
    loaded = load_transactions(f"{HEADER}\n{ROW}\n\n{row}\n".encode())
    assert loaded.transactions["transaction_id"].tolist() == ["T1"]
    assert loaded.total_rows == 2
    problem = loaded.problems.iloc[0]
    assert problem["строка"] == 4  # номер строки как в самом файле, пустая строка тоже считается
    assert reason in problem["причина"]


def test_lost_quote_spoils_one_row_only():
    lines = DEMO.read_text(encoding="utf-8").splitlines()
    lines[5] = lines[5].replace(",ACC", ',"ACC', 1)
    loaded = load_transactions("\n".join(lines).encode())
    assert loaded.total_rows == 1000
    assert len(loaded.problems) <= 1


def test_line_break_inside_quotes_is_allowed():
    rows = [ROW.replace("T1", f"T{number}") + ',"первая строка\nвторая, с запятой"' for number in range(3)]
    loaded = load_transactions("\n".join([f"{HEADER},comment", *rows]).encode())
    assert len(loaded.transactions) == 3
    assert loaded.problems.empty


@pytest.mark.parametrize("age", ["-5", "много", "9" * 30, "nan", "inf"])
def test_strange_age_counts_as_unknown(age):
    loaded = load_transactions(f"{HEADER}\n{ROW.replace('388', age)}".encode())
    assert loaded.transactions["sender_account_age_days"].isna().all()
    assert analyze(loaded.transactions).transfers["T1"].score < 40


def test_context_columns_may_be_empty():
    loaded = load_transactions(f"{HEADER}\nT1,2026-11-14 03:12,A1,A2,5000,,,\n".encode())
    row = loaded.transactions.iloc[0]
    assert (row["channel"], row["city"]) == (loading.UNKNOWN, loading.UNKNOWN)
    assert analyze(loaded.transactions).transfers["T1"].reasons


@pytest.mark.parametrize("seed", range(40))
def test_damaged_file_never_crashes(seed):
    """Портим демо-файл случайно: либо понятная ошибка, либо анализ оставшихся строк."""
    random = Random(seed)
    content = bytearray(b"\n".join(DEMO.read_bytes().splitlines()[:80]))
    for _ in range(random.choice([1, 5, 40, 400])):
        place = random.randrange(len(content))
        damage = random.choice([b"", b",", b"\n", b'"', b"\x00", b"-", b"9" * 30, bytes([random.randrange(256)])])
        content[place:place + random.randrange(3)] = damage
    try:
        loaded = load_transactions(bytes(content))
    except CsvError as error:
        assert str(error)
    else:
        scores = analyze(loaded.transactions).transactions["risk_score"]
        assert scores.between(0, 100).all()
