"""Обычные графики: операции по дням и сумма операции на фоне истории счёта."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from trace_lite import text
from trace_lite.analysis import Analysis
from trace_lite.config import HIGH
from trace_lite.ledger import Transfer
from ui.network_figures import FONT
from ui.style import FILL, INK, LINE, MUTED, PAPER


def days_figure(transactions: pd.DataFrame) -> go.Figure:
    """Сколько операций было каждый день и сколько из них с высоким риском."""
    days = transactions["timestamp"].dt.normalize()
    is_high = transactions["risk_level"] == HIGH
    calendar = pd.date_range(days.min(), days.max())
    figure = go.Figure()
    for name, chosen, color in (("Высокий риск", is_high, FILL[HIGH]), ("Остальные", ~is_high, "#C3D0D5")):
        count = days[chosen].value_counts().reindex(calendar, fill_value=0)
        figure.add_bar(
            x=calendar, y=count, name=name, marker={"color": color, "line": {"color": PAPER, "width": 1}},
            customdata=[text.day(day) for day in calendar],
            hovertemplate="%{customdata}: %{y}<extra>" + name + "</extra>")
    ticks = calendar[::max(1, len(calendar) // 8)]
    figure.update_layout(barmode="stack", bargap=0.18, legend={"orientation": "h", "x": 0, "y": 1.16})
    figure.update_xaxes(tickvals=ticks, ticktext=[text.day(day) for day in ticks])
    figure.update_yaxes(title={"text": "операций в день", "font": {"color": MUTED, "size": 12}})
    return _finish(figure, 260)


def history_figure(analysis: Analysis, item: Transfer) -> go.Figure:
    """Все суммы, которые отправлял счёт. Выбранная операция обведена, обычная сумма пунктиром."""
    outgoing = analysis.ledger.outgoing[item.sender]
    usual = analysis.features.usual(item)
    figure = go.Figure(go.Scatter(
        x=[other.time for other in outgoing], y=[other.amount for other in outgoing], mode="markers",
        marker={
            "size": [15 if other.id == item.id else 10 for other in outgoing],
            "color": [FILL[analysis.transfers[other.id].level] for other in outgoing],
            "line": {"color": [INK if other.id == item.id else PAPER for other in outgoing], "width": 2},
            "opacity": 1,
        },
        customdata=[[other.id, text.moment(other.time), text.money(other.amount)] for other in outgoing],
        hovertemplate="%{customdata[0]}, %{customdata[1]}<br>%{customdata[2]}<extra></extra>",
    ))
    figure.add_hline(y=usual.amount, line={"color": MUTED, "width": 1.5, "dash": "dot"})
    first, last = outgoing[0].time, outgoing[-1].time
    pad = max((last - first) * 0.08, pd.Timedelta(hours=12))
    figure.update_xaxes(range=[first - pad, last + pad], tickformat="%d.%m", nticks=5)
    amounts = [other.amount for other in outgoing] + [usual.amount]
    ticks = [value for power in range(2, 9) for value in (10 ** power, 3 * 10 ** power)
             if min(amounts) * 0.5 <= value <= max(amounts) * 2]
    figure.update_yaxes(type="log", tickvals=ticks, ticktext=[text.money(value) for value in ticks])
    return _finish(figure, 230)


def quality_figure(by_kind: pd.DataFrame) -> go.Figure:
    """Какую долю операций каждой схемы система нашла."""
    table = by_kind.iloc[::-1]
    figure = go.Figure(go.Bar(
        x=table["полнота"], y=table["схема"], orientation="h", marker={"color": "#00788C"}, width=0.55,
        text=[f"{text.percent(row.полнота)}, {row.найдено} из {row.операций}" for row in table.itertuples()],
        textposition="outside", textfont={"size": 13, "color": INK}, cliponaxis=False, hoverinfo="skip"))
    figure.update_xaxes(range=[0, 1.42], visible=False)
    _finish(figure, 60 + 34 * len(table))
    return figure.update_yaxes(showgrid=False, ticksuffix="  ", tickfont={"size": 13, "color": INK})


def _finish(figure: go.Figure, height: int) -> go.Figure:
    figure.update_layout(
        height=height, margin={"l": 8, "r": 8, "t": 30, "b": 8}, paper_bgcolor=PAPER, plot_bgcolor=PAPER,
        font={"family": FONT, "size": 13, "color": INK}, separators=", ",
        hoverlabel={"bgcolor": PAPER, "bordercolor": LINE, "font": {"family": FONT, "color": INK}},
    )
    figure.update_xaxes(showgrid=False, zeroline=False, tickfont={"color": MUTED, "size": 12}, automargin=True,
                        ticklabelstandoff=6)
    figure.update_yaxes(gridcolor="#E6EDEF", zeroline=False, tickfont={"color": MUTED, "size": 12}, automargin=True)
    return figure
