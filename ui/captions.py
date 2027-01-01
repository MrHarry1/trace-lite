"""Подписи счетов на графе: что написать и с какой стороны от узла, чтобы одна подпись не закрыла другую.

Ширину окна сервер не знает, поэтому место считаем на самом узком рисунке: где текст поместился там,
он поместится и на широком экране.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache

import numpy as np

from trace_lite import fonts, roles, text
from trace_lite.network import View
from ui.style import MUTED

NODE = 30  # диаметр узла в пикселях
CENTRE = 1.25  # во столько раз узел выбранного счёта крупнее
NAME, ROLE = 13, 11  # размер шрифта: номер счёта и суммы, роль
LINE = 17  # высота строки подписи
NARROW = 644  # ширина рисунка на телефоне без полей
DENSE = 3  # если счетов в столбце больше, стрелки идут тесно: суммы пишем не на них, а у счетов
CROWDED = 4  # если счетов в столбце больше, роли под ними не подписываем
LONG = 5  # с такого числа столбцов подписи занимают две строки, в узком месте страницы на столбец раньше
PLACES = ("bottom center", "top center", "bottom right", "bottom left", "top right", "top left")
PASSES = 5  # столько раз подписи уступают друг другу место, обычно хватает двух
APART = 6  # на столько пикселей подпись отстоит от чужого узла, чтобы её не приняли за его подпись
STAY = 3  # столько точек стрелки под текстом терпим, прежде чем искать следующее место

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # слева, сверху, справа, снизу

SIDES: tuple[Box, Box] = ((-np.inf, -np.inf, 0, np.inf), (NARROW, -np.inf, np.inf, np.inf))  # за края рисунка нельзя
ABOVE = 40  # столько пикселей над верхним счётом свободно, дальше идёт заголовок столбца


def columns(view: View) -> Counter[float]:
    """Сколько счетов в каждом столбце."""
    return Counter(x for x, _ in view.positions.values())


def captions(
    view: View, account_roles: dict[str, str], centre: str | None, layout: str, details: dict[str, str]
) -> tuple[list[str], list[str]]:
    """Подписи узлов и их места: сбоку у крайних столбцов, снизу у остальных."""
    in_column = columns(view)
    first, last = min(in_column), max(in_column)
    is_crowded = max(in_column.values()) > CROWDED
    is_fan = last - first == 1 and max(in_column.values()) > 1  # стрелки веером из одного узла или в один
    below = 12 if is_crowded or len(in_column) >= LONG else 19  # столько букв роли помещается в строку под узлом
    shown, places = [], []
    for name, (x, y) in view.positions.items():
        count = in_column[x]
        if layout == "ring":
            place, has_room = outside((x, y)), True
        elif layout == "vertical":
            place, has_room = "middle right", True
        elif x in (first, last) and (count > 1 or is_fan or layout == "arcs"):
            place, has_room = "middle left" if x == first else "middle right", count <= 2 or not is_crowded
        else:
            place, has_room = _off_arrows((x, y), in_column), count == 1 or not is_crowded
        role = account_roles.get(name, roles.ORDINARY)
        number = text.short_name(name)  # целиком номер виден при наведении
        caption = f"<b>{number}</b>" if name == centre else number
        if name in details:
            caption += f"<br>{details[name]}" if details[name] else ""
        elif has_room and role != roles.ORDINARY:
            is_roomy = layout in ("vertical", "ring")
            wrapped = role if is_roomy else wrap(role, below if place == "bottom center" else 14)
            caption += f"<br><span style='color:{MUTED};font-size:{ROLE}px'>{wrapped}</span>"
        shown.append(caption)
        places.append(place)
    return shown, places


def settled(
    view: View, shown: Sequence[str], places: Sequence[str], paths: Sequence[Sequence[Point]], row: int,
    centre: str | None
) -> tuple[list[str], list[str]]:
    """Переставляет подписи туда, где они не закрывают узлы, другие подписи и лишние стрелки.

    Если такого места нет, у счёта остаётся только номер: роль видна при наведении.
    """
    first, side = min(columns(view)), margin(view, shown, places)
    across = NARROW / (max(columns(view)) - first + 2 * side)

    def pixel(point: Point) -> Point:
        return (point[0] - first + side) * across, -point[1] * row

    names = list(view.positions)
    at = [pixel(point) for point in view.positions.values()]
    nodes = [_around(point, NODE * (CENTRE if name == centre else 1) + 2 * APART) for name, point in zip(names, at)]
    arrows = np.array([pixel(point) for path in paths for point in path]).reshape(-1, 2)
    walls = [*SIDES, (-np.inf, -np.inf, np.inf, min(y for _, y in [*at, *arrows]) - ABOVE)]
    now = [(caption, place, frame(point, caption, place, name == centre))
           for name, point, caption, place in zip(names, at, shown, places)]
    for _ in range(PASSES):
        before = list(now)
        for index, (name, caption, preferred) in enumerate(zip(names, shown, places)):
            others = [*walls, *(box for other, box in enumerate(nodes) if other != index),
                      *(box for other, (_, _, box) in enumerate(now) if other != index)]
            options = (preferred,) if preferred.startswith("middle") else (preferred, *PLACES)
            for content in dict.fromkeys((caption, caption.split("<br>")[0])):
                boxes = {place: frame(at[index], content, place, name == centre) for place in options}
                clashes = {place: sum(overlap(box, other) for other in others) for place, box in boxes.items()}
                best = min(options, key=lambda place: (
                    clashes[place], _crossed(boxes[place], arrows) + STAY * (place != preferred)))
                if not clashes[best]:
                    break
            now[index] = content, best, boxes[best]
        if now == before:
            break
    return [caption for caption, _, _ in now], [place for _, place, _ in now]


def margin(view: View, shown: Sequence[str], places: Sequence[str]) -> float:
    """Поле слева и справа от крайних столбцов, в котором подписи помещаются целиком."""
    in_column = columns(view)
    first, last = min(in_column), max(in_column)
    reach = 0.0
    for (x, _), caption, place in zip(view.positions.values(), shown, places):
        left, _, right, _ = frame((0, 0), caption, place)
        reach = max(reach, -left if x == first else 0, right if x == last else 0)
    return max(0.45, reach * (last - first) / (NARROW - 2 * reach))


def below(view: View, shown: Sequence[str], places: Sequence[str], row: int) -> float:
    """Поле под нижним счётом, в строках: самая низкая подпись тоже помещается целиком."""
    lowest = min(y for _, y in view.positions.values())
    return max(0.75, 0.1 + max(
        frame((0, 0), caption, place)[3] / row - (y - lowest)
        for (_, y), caption, place in zip(view.positions.values(), shown, places)))


def outside(point: Point) -> str:
    """Место подписи с внешней стороны круга: сбоку, сверху, снизу или наискосок."""
    x, y = point
    side = "right" if x > 0 else "left"
    if abs(y) <= 0.55:
        return f"middle {side}"
    return f"{'top' if y > 0 else 'bottom'} {side if abs(x) > 0.25 else 'center'}"


def wrap(content: str, width: int = 44) -> str:
    """Переносит длинную подсказку на новые строки."""
    lines = [""]
    for word in content.split(" "):
        if lines[-1] and len(lines[-1]) + 1 + len(word) > width:
            lines.append("")
        lines[-1] = f"{lines[-1]} {word}".strip()
    return "<br>".join(lines)


def _off_arrows(point: Point, in_column: Counter[float]) -> str:
    """Место подписи внутри рисунка: там, куда приходит меньше стрелок."""
    x, y = point
    if in_column[x] > 2:  # к верхним узлам стрелки приходят снизу, к нижним сверху
        return "top center" if y > 0 else "bottom center"
    from_left, from_right = in_column[x - 1] > DENSE, in_column[x + 1] > DENSE
    if from_left == from_right:
        return "bottom center"
    return "bottom right" if from_left else "bottom left"


# --- Место на рисунке в пикселях ----------------------------------------------------------------


def _around(point: Point, size: float) -> Box:
    """Квадрат, который занимает узел."""
    x, y = point
    return x - size / 2, y - size / 2, x + size / 2, y + size / 2


def frame(point: Point, caption: str, place: str, is_centre: bool = False) -> Box:
    """Прямоугольник, который займёт подпись. Plotly ставит её в таком отступе от середины узла."""
    gap = NODE * (CENTRE if is_centre else 1) / 2 / 0.8 + 1
    wide, high = _size(caption)
    (x, y), (vertical, horizontal) = point, place.split(" ")
    left = x + {"left": -gap - wide, "center": -wide / 2, "right": gap}[horizontal]
    top = y + {"top": -gap - high, "middle": -high / 2, "bottom": gap}[vertical]
    return left, top, left + wide, top + high


@lru_cache(maxsize=4096)
def _size(caption: str) -> Point:
    """Ширина и высота подписи. Роль набрана мельче, номер выбранного счёта жирный."""
    lines = [re.sub("<[^>]+>", "", line) for line in caption.split("<br>")]
    is_role = f"font-size:{ROLE}px" in caption
    wide = max(
        fonts.width(line, ROLE if is_role and index else NAME, is_bold=not index and caption.startswith("<b>"))
        for index, line in enumerate(lines))
    return wide, NAME + LINE * (len(lines) - 1)


def overlap(one: Box, other: Box) -> bool:
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


def _crossed(box: Box, arrows: np.ndarray) -> int:
    """Сколько точек стрелок попадает под подпись."""
    x, y = arrows[:, 0], arrows[:, 1]
    return int(np.count_nonzero((x > box[0]) & (x < box[2]) & (y > box[1]) & (y < box[3])))
