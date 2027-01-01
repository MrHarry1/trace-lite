"""Рисунки графа на Plotly: схема с движением денег, соседи счёта и вся сеть.

Цвет узла показывает риск счёта, форма показывает, что он делал с деньгами.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import sqrt

import plotly.graph_objects as go

from trace_lite import roles, text
from trace_lite.analysis import Analysis
from trace_lite.codes import RING, TWO_CITIES
from trace_lite.config import HIGH, level_of
from trace_lite.ledger import Transfer
from trace_lite.network import View
from trace_lite.schemes.base import Scheme
from ui.style import ACCENT, FILL, INK, LINE, MUTED, PAPER

FONT = "Golos Text, Segoe UI, sans-serif"
NODE = 30  # диаметр узла в пикселях
DOT = 13  # диаметр узла на карте всей сети
FADED = "#DCE5E8"
CALM_ARROW = "#B4C3C9"
HALO = ", ".join(["0 0 3px #FFFFFF"] * 5)  # белый контур, чтобы подписи читались поверх стрелок
SAMPLES = 32  # на столько отрезков делим дугу
FREE = 10  # у каждого конца стрелки столько отрезков без подсказки: там отвечает узел
DENSE = 3  # если счетов в столбце больше, стрелки идут тесно: суммы пишем не на них, а у счетов
CROWDED = 4  # если счетов в столбце больше, роли под ними не подписываем
LONG = 5  # с такого числа столбцов подписи занимают две строки, в узком месте страницы на столбец раньше
ARC = 43  # на столько пикселей разводим повторные переводы, чтобы между дугами поместилась подпись
BUNDLE = 3  # столько переводов между двумя счетами рисуем тесным пучком с общей подписью

PASS_ON = "diamond"  # получил и отправил дальше
KEEP = "square"  # собрал или получил в конце
SHAPES = {
    roles.MULE: PASS_ON, roles.SPLITTER: PASS_ON, roles.RING_MEMBER: PASS_ON,
    roles.COLLECTOR: KEEP, roles.FINAL: KEEP, roles.HOLDER: KEEP, roles.SERIES_RECEIVER: KEEP,
    roles.NIGHT_RECEIVER: KEEP, roles.UNUSUAL_RECEIVER: KEEP,
}
COLUMN_TITLES = {
    -2: "Кто платил им", -1: "Кто платил счёту", 0: "Счёт", 1: "Кому платил счёт", 2: "Кому платили они",
}

Point = tuple[float, float]


def shape(role: str) -> str:
    """Форма узла по роли счёта. У остальных счетов круг."""
    return SHAPES.get(role, "circle")


# --- Схема с движением денег --------------------------------------------------------------------


@dataclass(frozen=True)
class Sketch:
    """Всё, что нужно, чтобы нарисовать схему на любом шаге."""

    view: View
    scheme: Scheme
    analysis: Analysis
    paths: list[list[Point]]  # путь каждого перевода
    is_long: bool  # столбцов много, поэтому подписи стрелок занимают две строки


def scheme_figure(view: View, scheme: Scheme, analysis: Analysis, *, is_narrow: bool = False) -> go.Figure:
    """Схема целиком и кнопка, которая повторяет движение денег по шагам."""
    is_long = scheme.kind != RING and len(_columns(view)) >= LONG - is_narrow
    sketch = Sketch(view, scheme, analysis, _paths(view, scheme), is_long)
    figure = go.Figure(data=_scene(sketch, len(scheme.transfers), set(view.positions)))
    figure.frames = _movement(sketch)
    if scheme.kind == RING:
        lowest = min(y for _, y in view.positions.values())
        figure.update_xaxes(range=[-2.6, 2.6])
        figure.update_yaxes(range=[lowest - 0.5, 1.4], scaleanchor="x")
        height = round((1.9 - lowest) * 135)
    elif _is_vertical(view):
        figure.update_xaxes(range=[-0.12, 1])
        figure.update_yaxes(range=[0.4 - len(view.positions), 0.4])
        height = 92 * len(view.positions)
    else:
        height = _fit(figure, view)
    _finish(figure, height, controls=scheme, stop="Стоп" if _is_vertical(view) else "Остановить")
    return figure


def turned(view: View, scheme: Scheme) -> View | None:
    """Цепочка сверху вниз для узкого экрана. Круг или столбец из нескольких счетов так не нарисовать."""
    if scheme.kind == RING or max(_columns(view).values()) > 1:
        return None
    return replace(view, positions={name: (0.0, -x) for name, (x, _) in view.positions.items()})


def _is_vertical(view: View) -> bool:
    return len(_columns(view)) == 1


def _scene(sketch: Sketch, step: int, reached: set[str]) -> list[go.Scatter]:
    """Всё, что видно после step переводов. Остальные стрелки бледные."""
    view, scheme = sketch.view, sketch.scheme
    largest = max(item.amount for item in scheme.transfers)
    arrows = [
        _arrow(path, 1.5 + 3.5 * sqrt(item.amount / largest), ACCENT) if index < step else _arrow(path, 2, FADED)
        for index, (path, item) in enumerate(zip(sketch.paths, scheme.transfers))
    ]
    aside = _amounts_aside(view, scheme, step)
    again = {sender for (sender, _), count in _pairs(scheme).items() if count > 1}
    nodes = _nodes(view, scheme.roles, sketch.analysis, reached, layout=_layout(view, scheme), details=aside,
                   lowered=again)
    return [*arrows, _amounts(sketch, step, aside), nodes, _coin(None)]


def _layout(view: View, scheme: Scheme) -> str:
    """Круг, цепочка сверху вниз, веер повторных переводов между двумя счетами или обычные столбцы."""
    if scheme.kind == RING:
        return "ring"
    if _is_vertical(view):
        return "vertical"
    return "arcs" if max(_pairs(scheme).values()) > 2 else "columns"


def _movement(sketch: Sketch) -> list[go.Frame]:
    """Кадры: монета идёт по стрелке, пройденный путь остаётся цветным."""
    coin = len(sketch.paths) + 2  # номер слоя монеты в _scene
    stride = 4 if len(sketch.paths) <= 6 else 8
    reached = {sketch.scheme.transfers[0].sender}
    frames = [go.Frame(name="0", data=_scene(sketch, 0, reached))]
    for step, (item, path) in enumerate(zip(sketch.scheme.transfers, sketch.paths), start=1):
        reached = reached | {item.sender}
        frames += [
            go.Frame(name=f"{step}.{point}", traces=[coin], data=[_coin(path[point])])
            for point in range(0, SAMPLES, stride)
        ]
        reached = reached | {item.receiver}
        frames.append(go.Frame(name=str(step), data=_scene(sketch, step, reached)))
    return frames


def _paths(view: View, scheme: Scheme) -> list[list[Point]]:
    """Дуга для каждого перевода. Повторные переводы между двумя счетами расходятся веером."""
    total, tight = _pairs(scheme), _bundles(view, scheme)
    drawn: Counter[tuple[str, str]] = Counter()
    # середина дуги отходит от прямой вдвое меньше, чем её управляющая точка
    step = 2 * ARC / _row_height(view)
    paths = []
    for item in scheme.transfers:
        pair = item.sender, item.receiver
        start, end = view.positions[item.sender], view.positions[item.receiver]
        if scheme.kind == RING:
            bend = (start[0] + end[0]) * 0.2, (start[1] + end[1]) * 0.2
        else:
            bend = 0.0, ((total[pair] - 1) / 2 - drawn[pair]) * (step / 2 if item.receiver in tight else step)
        drawn[pair] += 1
        paths.append(_curve(start, end, bend))
    return paths


def _pairs(scheme: Scheme) -> Counter[tuple[str, str]]:
    """Сколько переводов между каждой парой счетов."""
    return Counter((item.sender, item.receiver) for item in scheme.transfers)


def _bundles(view: View, scheme: Scheme) -> set[str]:
    """Крайние счета, которым один и тот же счёт отправил много переводов. Если счетов всего два, места хватает."""
    in_column = _columns(view)
    if scheme.kind == RING or len(in_column) < 3:
        return set()
    return {receiver for (_, receiver), count in _pairs(scheme).items()
            if count >= BUNDLE and view.positions[receiver][0] == max(in_column)}


def _amounts(sketch: Sketch, step: int, aside: dict[str, str]) -> go.Scatter:
    """Суммы и время у стрелок, которые уже показаны."""
    scheme = sketch.scheme
    going_out = Counter(sender for sender, _ in _pairs(scheme))
    coming_in = Counter(receiver for _, receiver in _pairs(scheme))
    x, y, shown, places = [], [], [], []
    for path, item in zip(sketch.paths[:step], scheme.transfers):
        if item.sender in aside or item.receiver in aside:
            continue
        # у счёта, где стрелки сходятся или расходятся, тесно: подпись отодвигаем от него
        shift = SAMPLES // 8 * ((going_out[item.sender] > 1) - (coming_in[item.receiver] > 1))
        place = path[SAMPLES // 2 + shift]
        x.append(place[0])
        y.append(place[1])
        city = f"{item.city}, " if scheme.kind == TWO_CITIES else ""
        gap = "<br>" if sketch.is_long else ", "
        shown.append(f"<b>{text.money(item.amount)}</b>{gap}{city}{text.clock(item.time)}")
        places.append(_outside(place) if scheme.kind == RING else _beside(path))
    return go.Scatter(
        x=x, y=y, mode="markers+text", text=shown, textposition=places, cliponaxis=False, hoverinfo="skip",
        textfont={"size": 13, "color": INK, "shadow": HALO}, showlegend=False,
        marker={"size": 13, "opacity": 0},  # невидимая точка отодвигает подпись от стрелки
    )


def _amounts_aside(view: View, scheme: Scheme, step: int) -> dict[str, str]:
    """Суммы, которым не хватит места у стрелок: пишем их под номером счёта."""
    aside: dict[str, str] = {}
    if scheme.kind == RING or _is_vertical(view):
        return aside
    in_column, bundles = _columns(view), _bundles(view, scheme)
    edges = min(in_column), max(in_column)
    for name, (x, _) in view.positions.items():
        if in_column[x] <= DENSE and name not in bundles:
            continue
        if x not in edges and in_column[x] > CROWDED:
            aside[name] = ""  # внутри длинного столбца места нет и под счетами: суммы есть в таблице
            continue
        items = [item for item in scheme.transfers[:step] if name == item.receiver]
        items = items or [item for item in scheme.transfers[:step] if name == item.sender]
        many = text.plural(len(items), "перевод", "перевода", "переводов")
        detail = f", {text.clock(items[0].time)}" if len(items) == 1 else f"<br>{many}"
        # пустая строка держит номер счёта на месте, пока деньги до него не дошли
        aside[name] = f"{text.money(sum(item.amount for item in items))}{detail}" if items else text.NBSP
    return aside


def _beside(path: list[Point]) -> str:
    """Место подписи с внешней стороны рисунка, чтобы наклонная стрелка не шла по тексту."""
    rise = path[-1][1] - path[0][1]
    if path[0][0] == path[-1][0]:
        return "middle right"
    if abs(rise) < 0.2:
        return "top center"
    is_above = path[SAMPLES // 2][1] >= 0  # середина рисунка всегда на нулевой высоте
    return f"{'top' if is_above else 'bottom'} {'left' if is_above == (rise > 0) else 'right'}"


def _coin(point: Point | None) -> go.Scatter:
    """Монета, которая движется по стрелке."""
    x, y = ([point[0]], [point[1]]) if point else ([None], [None])
    return go.Scatter(x=x, y=y, mode="markers", hoverinfo="skip", showlegend=False,
                      marker={"size": 17, "color": INK, "line": {"color": PAPER, "width": 3}})


# --- Счёт и его соседи --------------------------------------------------------------------------


def account_figure(view: View, account: str, analysis: Analysis) -> go.Figure:
    """Слева те, кто платил счёту, справа те, кому платил он."""
    figure = go.Figure([*_risk_arrows(view, analysis),
                        _nodes(view, analysis.roles, analysis, set(view.positions), centre=account)])
    columns = {round(x) for x, _ in view.positions.values()}
    is_wide = len(columns) > 3  # пять заголовков в одну строку не помещаются в узкое окно
    for place in columns:
        title = "<br>".join(COLUMN_TITLES[place].rsplit(" ", 1)) if is_wide else COLUMN_TITLES[place]
        figure.add_annotation(x=place, y=1, yref="paper", yanchor="top", text=title, showarrow=False,
                              font={"size": 13, "color": MUTED})
    _finish(figure, _fit(figure, view, above=1.4 if is_wide else 1.0))
    return figure


# --- Группа и вся сеть --------------------------------------------------------------------------


def group_figure(view: View, analysis: Analysis) -> go.Figure:
    """Группа счетов, которые связаны рискованными переводами."""
    figure = go.Figure([*_risk_arrows(view, analysis), _nodes(view, analysis.roles, analysis, set(view.positions))])
    _finish(figure, _fit(figure, view))
    return figure


def network_figure(view: View, analysis: Analysis) -> go.Figure:
    """Все переводы файла: рискованные красные, остальные серым фоном."""
    calm_x: list[float | None] = []
    calm_y: list[float | None] = []
    risky = {}
    for sender, receiver, data in view.graph.edges(data=True):
        start, end = view.positions[sender], view.positions[receiver]
        if level_of(data["score"]) == HIGH:
            risky[_edge_hint(data, analysis)] = _curve(start, end)
        else:
            calm_x += [start[0], end[0], None]
            calm_y += [start[1], end[1], None]
    calm = go.Scatter(x=calm_x, y=calm_y, mode="lines", hoverinfo="skip", showlegend=False,
                      line={"color": FADED, "width": 1})
    arrows = [_arrow(path, 2, FILL[HIGH], gap=7) for path in risky.values()]
    # Стрелки на карте проходят прямо по узлам. Plotly выбирает меньшую из точек под курсором,
    # поэтому точки подсказок крупнее узлов: нажатие всегда достаётся узлу.
    figure = go.Figure([calm, *arrows, _hints(risky, size=DOT + 1), _dots(view, analysis)])
    _finish(figure, 760)
    return figure


# --- Стрелки и узлы -----------------------------------------------------------------------------


def _risk_arrows(view: View, analysis: Analysis) -> list[go.Scatter]:
    """Стрелки между счетами: красные рискованные, серые обычные. Толщина зависит от суммы."""
    edges = sorted(view.graph.edges(data=True), key=lambda edge: edge[2]["score"])
    largest = max((data["amount"] for _, _, data in edges), default=1.0)
    arrows, hints = [], {}
    for sender, receiver, data in edges:
        path = _route(view, sender, receiver)
        color = FILL[HIGH] if level_of(data["score"]) == HIGH else CALM_ARROW
        arrows.append(_arrow(path, 1.5 + 3.5 * sqrt(data["amount"] / largest), color))
        hints[_edge_hint(data, analysis)] = path
    return [*arrows, _hints(hints)]


def _route(view: View, sender: str, receiver: str) -> list[Point]:
    """Прямая к соседнему столбцу. Если на пути стоят другие счета, дуга обходит их."""
    start, end = view.positions[sender], view.positions[receiver]
    if abs(end[0] - start[0]) == 1:
        return _curve(start, end)
    others = [place for name, place in view.positions.items() if name not in (sender, receiver)]
    for size in range(2 * len(others) + 1):
        for bend in (size, -size):
            path = _curve(start, end, (bend * 0.2, 0.0) if start[0] == end[0] else (0.0, float(bend)))
            if not any(_covers(place, point) for place in others for point in path[4:-4]):
                return path
    return _curve(start, end)


def _covers(node: Point, point: Point) -> bool:
    """Попадает ли точка дуги на узел или на подпись над ним и под ним."""
    return abs(point[0] - node[0]) < 0.17 and abs(point[1] - node[1]) < 1.0


def _between(start: Point, end: Point) -> Point:
    """Середина отрезка."""
    return round((start[0] + end[0]) / 2, 3), round((start[1] + end[1]) / 2, 3)


def _curve(start: Point, end: Point, bend: Point = (0.0, 0.0)) -> list[Point]:
    """Точки дуги от start к end. bend сдвигает её середину."""
    centre = _between(start, end)
    middle = centre[0] + bend[0], centre[1] + bend[1]
    points = []
    for index in range(SAMPLES + 1):
        t = index / SAMPLES
        x, y = ((1 - t) ** 2 * start[axis] + 2 * t * (1 - t) * middle[axis] + t ** 2 * end[axis] for axis in (0, 1))
        points.append((round(x, 3), round(y, 3)))
    return points


def _arrow(path: list[Point], width: float, color: str, gap: float = NODE / 2 + 2) -> go.Scatter:
    """Линия со стрелкой на конце. Наконечник не доходит до центра узла на gap пикселей."""
    middle = path[SAMPLES // 2]
    is_straight = middle == _between(path[0], path[-1])
    # последний отрезок дуги длинный, чтобы на нём поместился наконечник
    drawn = [path[0], path[-1]] if is_straight else [*path[:SAMPLES - 2], path[-1]]
    last = len(drawn) - 1
    head = 7 + 1.6 * width
    return go.Scatter(
        x=[x for x, _ in drawn], y=[y for _, y in drawn], mode="lines+markers", showlegend=False,
        line={"color": color, "width": width, "simplify": False},
        marker={
            "symbol": "triangle-up", "angleref": "previous", "color": color, "opacity": [0] * last + [1],
            "size": [0] * last + [head], "standoff": [0] * last + [gap + head / 2],
        },
        hoverinfo="skip",
    )


def _hints(paths: dict[str, list[Point]], size: int = 6) -> go.Scatter:
    """Невидимые точки вдоль стрелок: при наведении на них всплывает описание перевода."""
    places = [(point, hint) for hint, path in paths.items() for point in path[FREE:-FREE]]
    return go.Scatter(
        x=[x for (x, _), _ in places], y=[y for (_, y), _ in places], mode="markers", showlegend=False,
        marker={"size": size, "opacity": 0}, hovertext=[hint for _, hint in places],
        hovertemplate="%{hovertext}<extra></extra>",
    )


def _nodes(
    view: View, account_roles: dict[str, str], analysis: Analysis, reached: set[str],
    centre: str | None = None, layout: str = "columns", details: dict[str, str] | None = None,
    lowered: Iterable[str] = (),
) -> go.Scatter:
    """Крупные узлы с подписями. Счета, до которых деньги ещё не дошли, бледные."""
    names = list(view.positions)
    shown, places = _captions(view, account_roles, centre, layout, details or {})
    for index, (name, place) in enumerate(zip(names, places)):
        if name in lowered and place == "bottom right":  # справа из этого счёта выходит пучок дуг
            shown[index] = f"{text.NBSP}<br>{shown[index]}"
    return go.Scatter(
        x=[view.positions[name][0] for name in names], y=[view.positions[name][1] for name in names],
        mode="markers+text", text=shown, textposition=places,
        textfont={"size": 13, "color": INK, "shadow": HALO}, cliponaxis=False, showlegend=False, customdata=names,
        marker={
            "size": [NODE * (1.25 if name == centre else 1) for name in names],
            "symbol": [shape(account_roles.get(name, roles.ORDINARY)) for name in names],
            "color": [FILL[analysis.accounts[name].level] if name in reached else FADED for name in names],
            "opacity": 1,
            "line": {"color": [INK if name == centre else PAPER for name in names],
                     "width": [3 if name == centre else 2 for name in names]},
        },
        hovertext=[_node_hint(name, analysis) for name in names], hovertemplate="%{hovertext}<extra></extra>",
    )


def _dots(view: View, analysis: Analysis) -> go.Scatter:
    """Мелкие узлы для карты сети. Рискованные рисуются поверх остальных."""
    names = sorted(view.positions, key=lambda name: analysis.accounts[name].score)
    return go.Scatter(
        x=[view.positions[name][0] for name in names], y=[view.positions[name][1] for name in names],
        mode="markers", showlegend=False, customdata=names,
        marker={
            "size": DOT, "opacity": 1, "line": {"color": PAPER, "width": 1.5},
            "symbol": [shape(analysis.roles[name]) for name in names],
            "color": [FILL[analysis.accounts[name].level] for name in names],
        },
        hovertext=[_node_hint(name, analysis) for name in names], hovertemplate="%{hovertext}<extra></extra>",
    )


def _captions(
    view: View, account_roles: dict[str, str], centre: str | None, layout: str, details: dict[str, str]
) -> tuple[list[str], list[str]]:
    """Подписи узлов и их места: сбоку у крайних столбцов, снизу у остальных."""
    in_column = _columns(view)
    first, last = min(in_column), max(in_column)
    is_crowded = max(in_column.values()) > CROWDED
    is_fan = last - first == 1 and max(in_column.values()) > 1  # стрелки веером из одного узла или в один
    below = 12 if is_crowded or len(in_column) >= LONG else 19  # столько букв роли помещается в строку под узлом
    shown, places = [], []
    for name, (x, y) in view.positions.items():
        count = in_column[x]
        if layout == "ring":
            place, has_room = _outside((x, y)), True
        elif layout == "vertical":
            place, has_room = "middle right", True
        elif x in (first, last) and (count > 1 or is_fan or layout == "arcs"):
            place, has_room = "middle left" if x == first else "middle right", count <= 2 or not is_crowded
        else:
            place, has_room = _off_arrows((x, y), in_column), count == 1 or not is_crowded
        role = account_roles.get(name, roles.ORDINARY)
        caption = f"<b>{name}</b>" if name == centre else name
        if name in details:
            caption += f"<br>{details[name]}" if details[name] else ""
        elif has_room and role != roles.ORDINARY:
            is_roomy = layout in ("vertical", "ring")
            wrapped = role if is_roomy else _wrap(role, below if place == "bottom center" else 14)
            caption += f"<br><span style='color:{MUTED};font-size:11px'>{wrapped}</span>"
        shown.append(caption)
        places.append(place)
    return shown, places


def _off_arrows(point: Point, in_column: Counter[float]) -> str:
    """Место подписи внутри рисунка: там, куда приходит меньше стрелок."""
    x, y = point
    if in_column[x] > 2:  # к верхним узлам стрелки приходят снизу, к нижним сверху
        return "top center" if y > 0 else "bottom center"
    from_left, from_right = in_column[x - 1] > DENSE, in_column[x + 1] > DENSE
    if from_left == from_right:
        return "bottom center"
    return "bottom right" if from_left else "bottom left"


def _columns(view: View) -> Counter[float]:
    """Сколько счетов в каждом столбце."""
    return Counter(x for x, _ in view.positions.values())


def _outside(point: Point) -> str:
    """Место подписи с внешней стороны круга: сбоку, сверху, снизу или наискосок."""
    x, y = point
    side = "right" if x > 0 else "left"
    if abs(y) <= 0.55:
        return f"middle {side}"
    return f"{'top' if y > 0 else 'bottom'} {side if abs(x) > 0.25 else 'center'}"


# --- Подсказки и оформление ---------------------------------------------------------------------


def _node_hint(account: str, analysis: Analysis) -> str:
    found = analysis.accounts[account]
    return (f"<b>{account}</b>, {analysis.roles[account]}<br>"
            f"Риск {found.score} из 100, {found.level.lower()}<br>{_wrap(found.reasons[0])}")


def _edge_hint(data: dict, analysis: Analysis) -> str:
    items: list[Transfer] = data["transfers"]
    riskiest = max(items, key=lambda item: analysis.transfers[item.id].score)
    many = text.plural(len(items), "перевод", "перевода", "переводов")
    return (f"<b>{items[0].sender} → {items[0].receiver}</b><br>{many}, {text.money(data['amount'])}<br>"
            f"Самый рискованный: {riskiest.id}, {text.moment(riskiest.time)}, оценка {data['score']}")


def _wrap(content: str, width: int = 44) -> str:
    """Переносит длинную подсказку на новые строки."""
    lines = [""]
    for word in content.split(" "):
        if lines[-1] and len(lines[-1]) + 1 + len(word) > width:
            lines.append("")
        lines[-1] = f"{lines[-1]} {word}".strip()
    return "<br>".join(lines)


def _row_height(view: View) -> int:
    """Сколько пикселей между соседними счетами в столбце."""
    in_column = _columns(view)
    tallest = max(in_column.values())
    if tallest == 2 and len(in_column) > 3:
        return 140  # нижняя стрелка идёт полого, и её подпись не должна лечь на подпись счёта
    if tallest <= CROWDED:
        return 96
    # внутри рисунка подписи стоят между узлами, поэтому там нужно больше места
    return 64 if any(count > CROWDED for x, count in in_column.items() if min(in_column) < x < max(in_column)) else 50


def _fit(figure: go.Figure, view: View, *, above: float = 0.6) -> int:
    """Задаёт границы рисунка и возвращает высоту, при которой подписи не наезжают на узлы."""
    in_column = _columns(view)
    if max(in_column.values()) > 2:  # у верхних узлов подпись сверху
        above = max(above, 0.85)
    first, last = min(in_column), max(in_column)
    has_side_captions = (in_column[first] > 1 or in_column[last] > 1
                         or in_column[first + 1] > CROWDED or in_column[last - 1] > CROWDED)
    side = max(0.45, 0.26 * (last - first)) if has_side_captions else 0.45
    heights = [y for trace in figure.data for y in trace.y if y is not None]
    top, bottom = max(heights) + above, min(heights) - 0.75
    figure.update_xaxes(range=[first - side, last + side])
    figure.update_yaxes(range=[bottom, top])
    return round((top - bottom) * _row_height(view))


def _finish(figure: go.Figure, height: int, controls: Scheme | None = None, stop: str = "") -> None:
    """Общее оформление: без осей, свой шрифт, подсказки на белом."""
    figure.update_xaxes(visible=False)
    figure.update_yaxes(visible=False)
    figure.update_layout(
        height=height + 16, margin={"l": 8, "r": 8, "t": 8, "b": 8}, paper_bgcolor=PAPER, plot_bgcolor=PAPER,
        font={"family": FONT, "color": INK, "size": 13}, showlegend=False, dragmode="pan", clickmode="event+select",
        hoverlabel={"bgcolor": PAPER, "bordercolor": LINE, "font": {"family": FONT, "size": 13, "color": INK}},
    )
    # после нажатия рисунок не бледнеет, а невидимые точки остаются невидимыми
    figure.update_traces(unselected={"marker": {"opacity": 1}, "textfont": {"color": INK}})
    figure.update_traces(unselected={"marker": {"opacity": 0}}, selector={"marker.opacity": 0})
    if controls:
        figure.update_layout(height=height + 126, margin={"t": 54, "b": 72})
        _add_controls(figure, controls, stop)


def _add_controls(figure: go.Figure, scheme: Scheme, stop: str) -> None:
    """Кнопка «Показать движение денег» и ползунок по шагам."""
    play = {"frame": {"duration": 70, "redraw": True}, "transition": {"duration": 0}, "fromcurrent": False}
    jump = {"mode": "immediate", "frame": {"duration": 0, "redraw": True}, "transition": {"duration": 0}}
    figure.update_layout(
        updatemenus=[{
            "type": "buttons", "direction": "left", "showactive": False,
            "x": 0, "xanchor": "left", "y": 1, "yanchor": "bottom", "pad": {"b": 12},
            "bgcolor": PAPER, "bordercolor": ACCENT, "font": {"color": ACCENT, "size": 14},
            "buttons": [
                {"label": "▶ Показать движение денег", "method": "animate", "args": [None, play]},
                {"label": stop, "method": "animate", "args": [[None], jump]},
            ],
        }],
        sliders=[{
            "active": len(scheme.transfers), "x": 0.02, "len": 0.96, "y": 0, "yanchor": "top", "pad": {"t": 14},
            "currentvalue": {"visible": False}, "font": {"size": 12, "color": MUTED},
            "bgcolor": LINE, "activebgcolor": ACCENT, "bordercolor": LINE, "tickcolor": LINE,
            "steps": [
                {"label": label, "method": "animate", "args": [[str(step)], jump]}
                for step, label in enumerate(["Начало", *(text.clock(item.time) for item in scheme.transfers)])
            ],
        }],
    )
