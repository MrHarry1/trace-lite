"""Рисунки графа на Plotly: схема с движением денег, соседи счёта и вся сеть.

Цвет узла показывает риск счёта, форма показывает, что он делал с деньгами.
"""

from __future__ import annotations

from collections import Counter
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
from ui import captions
from ui.captions import CENTRE, CROWDED, DENSE, NODE, columns, outside, wrap
from ui.style import ACCENT, FILL, INK, LINE, MUTED, PAPER

FONT = "Golos Text, Segoe UI, sans-serif"
DOT = 13  # диаметр узла на карте всей сети
FADED = "#DCE5E8"
CALM_ARROW = "#B4C3C9"
HALO = ", ".join(["0 0 3px #FFFFFF"] * 5)  # белый контур, чтобы подписи читались поверх стрелок
SAMPLES = 32  # на столько отрезков делим дугу
FREE = 10  # у каждого конца стрелки столько отрезков без подсказки: там отвечает узел
CLEAR = 36  # дуга обходит чужой счёт на столько пикселей, чтобы не задеть его подпись
ARC = 43  # на столько пикселей разводим повторные переводы, чтобы между дугами поместилась подпись
SPACIOUS = 3  # пока столбцов не больше, сумма и время у стрелки помещаются в одну строку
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


def scheme_figure(view: View, scheme: Scheme, analysis: Analysis) -> go.Figure:
    """Схема целиком и кнопка, которая повторяет движение денег по шагам."""
    is_long = scheme.kind != RING and len(columns(view)) > SPACIOUS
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
    """Цепочка сверху вниз для узкого экрана. Круг, столбец счетов и пучок стрелок так не нарисовать."""
    if scheme.kind == RING or max(columns(view).values()) > 1 or max(_pairs(scheme).values()) > 1:
        return None
    return replace(view, positions={name: (0.0, -x) for name, (x, _) in view.positions.items()})


def _is_vertical(view: View) -> bool:
    return len(columns(view)) == 1


def _scene(sketch: Sketch, step: int, reached: set[str]) -> list[go.Scatter]:
    """Всё, что видно после step переводов. Остальные стрелки бледные."""
    view, scheme = sketch.view, sketch.scheme
    largest = max(item.amount for item in scheme.transfers)
    arrows = [
        _arrow(path, 1.5 + 3.5 * sqrt(item.amount / largest), ACCENT) if index < step else _arrow(path, 2, FADED)
        for index, (path, item) in enumerate(zip(sketch.paths, scheme.transfers))
    ]
    aside = _amounts_aside(view, scheme, step)
    shown, places = captions.captions(view, scheme.roles, None, _layout(view, scheme), aside)
    again = {sender for (sender, _), count in _pairs(scheme).items() if count > 1}
    for index, (name, place) in enumerate(zip(view.positions, places)):
        if name in again and place == "bottom right":  # справа из этого счёта выходит пучок дуг
            shown[index] = f"{text.NBSP}<br>{shown[index]}"
    nodes = _nodes(view, scheme.roles, sketch.analysis, reached, shown, places)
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
    in_column = columns(view)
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
        places.append(outside(place) if scheme.kind == RING else _beside(path))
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
    in_column, bundles = columns(view), _bundles(view, scheme)
    edges = min(in_column), max(in_column)
    is_dense = max(in_column.values()) > DENSE
    for name, (x, _) in view.positions.items():
        is_fan = is_dense and x in edges and in_column[x] > 1  # стрелки расходятся рядом с подписью соседа
        if in_column[x] <= DENSE and not is_fan and name not in bundles:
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
    figure = _risks(view, analysis, account)
    places = columns(view)
    is_wide = len(places) > 3  # пять заголовков в одну строку не помещаются в узкое окно
    for place in places:
        title = COLUMN_TITLES[round(place)]
        figure.add_annotation(x=place, y=1, yref="paper", yanchor="top", showarrow=False,
                              text="<br>".join(title.rsplit(" ", 1)) if is_wide else title,
                              font={"size": 13, "color": MUTED})
    # над верхним счётом помещаются его подпись и заголовок столбца
    _finish(figure, _fit(figure, view, above=(88 if is_wide else 70) / _row_height(view)))
    return figure


# --- Группа и вся сеть --------------------------------------------------------------------------


def group_figure(view: View, analysis: Analysis) -> go.Figure:
    """Группа счетов, которые связаны рискованными переводами."""
    figure = _risks(view, analysis)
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


def _risks(view: View, analysis: Analysis, centre: str | None = None) -> go.Figure:
    """Счета и стрелки между ними: красные рискованные, серые обычные. Толщина зависит от суммы."""
    edges = sorted(view.graph.edges(data=True), key=lambda edge: edge[2]["score"])
    largest = max((data["amount"] for _, _, data in edges), default=1.0)
    arrows, hints = [], {}
    for sender, receiver, data in edges:
        path = _route(view, sender, receiver)
        color = FILL[HIGH] if level_of(data["score"]) == HIGH else CALM_ARROW
        arrows.append(_arrow(path, 1.5 + 3.5 * sqrt(data["amount"] / largest), color))
        hints[_edge_hint(data, analysis)] = path
    shown, places = captions.captions(view, analysis.roles, centre, "columns", {})
    shown, places = captions.settled(view, shown, places, list(hints.values()), _row_height(view), centre)
    nodes = _nodes(view, analysis.roles, analysis, set(view.positions), shown, places, centre)
    return go.Figure([*arrows, _hints(hints), nodes])


def _route(view: View, sender: str, receiver: str) -> list[Point]:
    """Прямая к соседнему столбцу. Если на пути стоят другие счета, дуга обходит их."""
    start, end = view.positions[sender], view.positions[receiver]
    if abs(end[0] - start[0]) == 1:
        return _curve(start, end)
    others = [place for name, place in view.positions.items() if name not in (sender, receiver)]
    near = CLEAR / _row_height(view)
    for size in range(4 * len(others) + 1):
        for bend in (size / 2, -size / 2):
            path = _curve(start, end, (bend * 0.2, 0.0) if start[0] == end[0] else (0.0, bend))
            if not any(abs(x - node[0]) < 0.17 and abs(y - node[1]) < near
                       for node in others for x, y in path[4:-4]):
                return path
    return _curve(start, end)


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
    shown: list[str], places: list[str], centre: str | None = None,
) -> go.Scatter:
    """Крупные узлы с подписями. Счета, до которых деньги ещё не дошли, бледные."""
    names = list(view.positions)
    return go.Scatter(
        x=[view.positions[name][0] for name in names], y=[view.positions[name][1] for name in names],
        mode="markers+text", text=shown, textposition=places,
        textfont={"size": 13, "color": INK, "shadow": HALO}, cliponaxis=False, showlegend=False, customdata=names,
        marker={
            "size": [NODE * (CENTRE if name == centre else 1) for name in names],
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


# --- Подсказки и оформление ---------------------------------------------------------------------


def _node_hint(account: str, analysis: Analysis) -> str:
    found = analysis.accounts[account]
    return (f"<b>{account}</b>, {analysis.roles[account]}<br>"
            f"Риск {found.score} из 100, {found.level.lower()}<br>{wrap(found.reasons[0])}")


def _edge_hint(data: dict, analysis: Analysis) -> str:
    items: list[Transfer] = data["transfers"]
    riskiest = max(items, key=lambda item: analysis.transfers[item.id].score)
    many = text.plural(len(items), "перевод", "перевода", "переводов")
    return (f"<b>{items[0].sender} → {items[0].receiver}</b><br>{many}, {text.money(data['amount'])}<br>"
            f"Самый рискованный: {riskiest.id}, {text.moment(riskiest.time)}, оценка {data['score']}")


def _row_height(view: View) -> int:
    """Сколько пикселей между соседними счетами в столбце."""
    in_column = columns(view)
    tallest = max(in_column.values())
    if tallest == 2 and len(in_column) > 3:
        return 140  # нижняя стрелка идёт полого, и её подпись не должна лечь на подпись счёта
    if tallest <= CROWDED:
        return 96
    # внутри рисунка подписи стоят между узлами, поэтому там нужно больше места
    inside = sorted(place for place in view.positions.values() if min(in_column) < place[0] < max(in_column))
    gaps = [upper[1] - lower[1] for lower, upper in zip(inside, inside[1:]) if lower[0] == upper[0]]
    return round(max(50, 64 / min(gaps, default=2)))


def _fit(figure: go.Figure, view: View, *, above: float = 0.6) -> int:
    """Задаёт границы рисунка и возвращает высоту, при которой подписи не наезжают на узлы."""
    in_column = columns(view)
    if max(in_column.values()) > 2:  # у верхних узлов подпись сверху
        above = max(above, 0.85)
    nodes, row = next(trace for trace in figure.data if trace.customdata is not None), _row_height(view)
    side = captions.margin(view, nodes.text, nodes.textposition)
    heights = [y for trace in figure.data for y in trace.y if y is not None]
    top, bottom = max(heights) + above, min(heights) - captions.below(view, nodes.text, nodes.textposition, row)
    figure.update_xaxes(range=[min(in_column) - side, max(in_column) + side])
    figure.update_yaxes(range=[bottom, top])
    return round((top - bottom) * row)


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
