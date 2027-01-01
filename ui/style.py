"""Цвета, оформление и маленькие блоки HTML, из которых собраны страницы.

Цвет в интерфейсе означает только риск: серый низкий, янтарный средний, красный высокий.
Бирюзовый показывает, на что можно нажать.
"""

from __future__ import annotations

from base64 import b64encode
from collections.abc import Iterable
from html import escape

import streamlit as st

from trace_lite import text
from trace_lite.config import HIGH, LOW, MEDIUM
from trace_lite.scoring import Assessment

INK = "#10242D"
MUTED = "#566A73"
LINE = "#D3DEE2"
PANEL = "#EFF4F6"
PAPER = "#FFFFFF"
ACCENT = "#00788C"

FILL = {HIGH: "#D6372F", MEDIUM: "#F0A31C", LOW: "#93A5AD"}
TEXT = {HIGH: "#B0231C", MEDIUM: "#875000", LOW: MUTED}
TINT = {HIGH: "#FCECEA", MEDIUM: "#FEF4E0", LOW: PANEL}

DISCLAIMER = "Подсказка для аналитика, не автоматическое обвинение"

CSS = f"""
<style>
.stAppHeader, .stSidebar {{ background: {INK}; }}  /* на телефоне меню открывается сбоку */
:is(.stAppHeader, .stSidebar) :is(a, a span, button, button span) {{ color: #C9D8DD; }}
:is(.stAppHeader, .stSidebar) a[aria-current="page"], :is(.stAppHeader, .stSidebar) a[aria-current="page"] span {{
  color: #FFFFFF; font-weight: 600; }}
:is(.stAppHeader, .stSidebar) a:hover {{ background: #1D3A46; }}
:is(.stAppHeader, .stSidebar) a[aria-current="page"] {{ background: #25505F; }}
[data-testid="stMainBlockContainer"] {{ max-width: 1320px; padding-top: 5.25rem; padding-bottom: 3rem; }}
@media (max-width: 1200px) {{ [data-testid="stMainBlockContainer"] {{ padding-left: 2rem; padding-right: 2rem; }} }}
h1, h2, h3 {{ letter-spacing: -0.01em; text-wrap: balance; }}
.t-note {{ color: {MUTED}; font-size: 0.875rem; line-height: 1.45; max-width: 75ch; margin: 0; }}
.t-lead {{ font-size: 1.0625rem; line-height: 1.55; max-width: 84ch; margin: 0; text-wrap: pretty; }}
.t-num {{ font-variant-numeric: tabular-nums; }}
.stHtml .t-facts, .stHtml .t-reasons, .stHtml .t-case dl {{ padding: 0; }}  /* иначе Streamlit сдвигает списки вправо */

.t-facts {{ display: flex; flex-wrap: wrap; gap: 0.75rem 2.75rem; margin: 0; }}
.t-facts div {{ min-width: 0; }}
.t-facts dt {{ color: {MUTED}; font-size: 0.875rem; }}
.t-facts dd {{ margin: 0; font-size: 1.5rem; font-weight: 620; line-height: 1.3; }}

.t-level {{ display: inline-flex; align-items: baseline; gap: 0.4rem; white-space: nowrap; font-weight: 600; }}
.t-level b {{ font-size: 2.5rem; line-height: 1; font-weight: 680; font-variant-numeric: tabular-nums; }}
.t-level.small b {{ font-size: 1.75rem; }}

.t-bar {{ display: flex; gap: 2px; height: 14px; margin: 0.25rem 0 0.6rem; }}
.t-bar span {{ min-width: 4px; }}
.t-bar span:first-child {{ border-radius: 4px 0 0 4px; }}
.t-bar span:last-child {{ border-radius: 0 4px 4px 0; }}
.t-key {{ display: flex; flex-wrap: wrap; gap: 0.35rem 1.5rem; font-size: 0.9375rem; }}
.t-key span {{ display: inline-flex; align-items: center; gap: 0.45rem; }}
.t-key i {{ width: 12px; height: 12px; border-radius: 50%; flex: none; }}
.t-key img {{ flex: none; }}

.st-key-knobs [data-testid="stSliderTickBar"] {{ display: none; }}  /* крайние значения ложатся на точки */
@media (min-width: 761px) {{ .st-key-beside {{ position: sticky; top: 5rem; }} }}  /* ответ рядом с любым ползунком */
.t-dots {{ display: flex; justify-content: space-between; margin-top: -0.35rem; }}
.t-dots .count {{ border: 0; display: flex; justify-content: center; height: auto; white-space: nowrap;
  color: {MUTED}; font-size: 0.8125rem; font-style: normal; font-variant-numeric: tabular-nums; }}
.t-dots .count.other {{ color: {ACCENT}; font-weight: 700; }}
:is(.t-dots, .t-dot-key) i {{ width: 10px; height: 10px; border-radius: 50%; border: 2px solid; flex: none; }}
:is(.t-dots, .t-dot-key) .whole {{ background: currentColor; }}
:is(.t-dots, .t-dot-key) .part {{ background: linear-gradient(90deg, currentColor 50%, transparent 50%); }}

.t-reasons {{ margin: 0; list-style: none; display: grid; gap: 0.6rem; }}
.t-reasons li {{ display: grid; grid-template-columns: 2.6rem 1fr; gap: 0.75rem; align-items: baseline;
  line-height: 1.45; margin: 0; }}
.t-reasons b {{ font-variant-numeric: tabular-nums; font-weight: 650; white-space: nowrap; }}
.t-reasons small {{ display: block; color: {MUTED}; font-size: 0.875rem; }}

.t-case {{ display: grid; grid-template-columns: 4.25rem 7.5rem minmax(0, 1fr) auto; gap: 0.25rem 1.25rem;
  align-items: center; }}
.t-case > b {{ font-size: 2rem; line-height: 1; font-weight: 680; font-variant-numeric: tabular-nums; }}
.t-case > b small {{ display: block; font-size: 0.8125rem; font-weight: 500; margin-top: 0.25rem; }}
.t-case h3 {{ font-size: 1.0625rem; font-weight: 620; margin: 0 0 0.2rem; padding: 0; }}
.t-case p {{ margin: 0; line-height: 1.45; font-size: 0.9375rem; max-width: 78ch; }}
.t-case p + p {{ margin-top: 0.35rem; }}
.t-case dl {{ margin: 0; text-align: right; font-variant-numeric: tabular-nums; }}
.t-case dt {{ font-weight: 620; font-size: 1.0625rem; white-space: nowrap; }}
.t-case dd {{ margin: 0; color: {MUTED}; font-size: 0.875rem; white-space: nowrap; }}
@media (max-width: 760px) {{
  .t-case {{ grid-template-columns: 3.5rem 1fr; }}
  .t-case .t-mini {{ display: none; }}
  .t-case dl {{ grid-column: 2; text-align: left; }}
}}

.t-draft {{ border: 1px solid {LINE}; border-radius: 6px; padding: 0.9rem 1rem; background: {PANEL}; }}
.t-draft strong {{ display: block; font-size: 0.875rem; color: {MUTED}; font-weight: 600; margin-bottom: 0.4rem; }}
.t-draft p {{ margin: 0 0 0.5rem; line-height: 1.5; }}
.t-draft p:last-child {{ margin-bottom: 0; }}

/* Подписи поля загрузки в Streamlit только английские, поэтому заменяем их здесь. */
[data-testid="stFileUploaderDropzone"] button p {{ font-size: 0; }}
[data-testid="stFileUploaderDropzone"] button p::after {{ content: "Выбрать файл"; font-size: 1rem; }}
[data-testid="stFileUploaderDropzoneInstructions"] span {{ font-size: 0; }}
[data-testid="stFileUploaderDropzoneInstructions"] span::after {{
  content: "или перетащите его сюда. CSV до 50 МБ"; font-size: 0.875rem; }}

/* Реклама Streamlit для разработчиков. Она видна, если на компьютере есть ИИ-помощник для кода, и закрывает кнопки. */
[data-testid="stSkillsNudge"] {{ display: none; }}

.st-key-swipe {{ overflow-x: auto; }}  /* граф на телефоне шире экрана, его листают вбок */
.st-key-swipe > div {{ min-width: 660px; }}

.t-text p {{ margin: 0 0 0.75rem; max-width: 75ch; line-height: 1.5; }}
/* Таблица из чисел: они стоят по правому краю, а на телефоне все колонки помещаются на экран.
   Выравнивание и отступы Streamlit задаёт в самих ячейках, поэтому здесь important. */
[class*="st-key-numbers"] :is(th, td):not(:first-child) {{ text-align: right !important; }}
@media (max-width: 640px) {{
  [class*="st-key-numbers"] :is(th, td) {{ font-size: 0.75rem; padding: 0.4rem 0.25rem !important; }}
  /* Широкие таблицы: строка превращается в карточку. Первым стоит название, под ним остальное. */
  :is(.st-key-columns, .st-key-rules, .st-key-borders) thead {{ display: none; }}
  :is(.st-key-columns, .st-key-rules, .st-key-borders) tr {{ display: grid; grid-template-columns: 1fr auto;
    gap: 0.2rem 1rem; padding: 0.6rem 0.75rem; border-bottom: 1px solid {LINE}; }}
  :is(.st-key-columns, .st-key-rules, .st-key-borders) tr:last-child {{ border-bottom: 0; }}
  :is(.st-key-columns, .st-key-rules, .st-key-borders) :is(th, td) {{ border: 0 !important; padding: 0 !important; }}
  :is(.st-key-columns, .st-key-rules, .st-key-borders) th {{ color: {INK} !important; font-weight: 600 !important; }}
  :is(.st-key-columns, .st-key-rules) td:nth-of-type(1) {{ grid-area: 2 / 1 / 3 / 3; }}
  :is(.st-key-columns, .st-key-rules) td:nth-of-type(2) {{ grid-area: 1 / 2; }}
  .st-key-rules td:nth-of-type(n + 3) {{ display: none; }}
  .st-key-borders tr {{ grid-template-columns: repeat(3, 1fr); }}
  .st-key-borders th {{ grid-column: 1 / -1; }}
  .st-key-borders td::before {{ display: block; color: {MUTED}; font-size: 0.75rem; }}
  .st-key-borders td:nth-of-type(1)::before {{ content: "обычные счета"; }}
  .st-key-borders td:nth-of-type(2)::before {{ content: "найденные схемы"; }}
  .st-key-borders td:nth-of-type(3)::before {{ content: "наша граница"; }}
}}

.t-foot {{ border-top: 1px solid {LINE}; margin-top: 2.5rem; padding-top: 0.9rem; color: {MUTED};
  font-size: 0.875rem; }}
</style>
"""


def html(content: str) -> None:
    """Показывает готовый HTML."""
    st.html(content)


def picture(svg: str, width: int, height: int, css_class: str = "") -> str:
    """Рисунок SVG в виде картинки: сам тег svg Streamlit из HTML вырезает."""
    code = b64encode(svg.encode()).decode()
    return f'<img class="{css_class}" src="data:image/svg+xml;base64,{code}" width="{width}" height="{height}" alt="">'


def note(content: str) -> None:
    """Пояснение мелким текстом."""
    html(f'<p class="t-note">{escape(content)}</p>')


def lead(content: str) -> None:
    """Вводная фраза под заголовком."""
    html(f'<p class="t-lead">{escape(content)}</p>')


def paragraphs(items: Iterable[tuple[str, str]]) -> None:
    """Абзацы с выделенным началом: вывод и пояснение к нему."""
    html('<div class="t-text">' + "".join(
        f"<p><b>{escape(start)}</b> {escape(rest)}</p>" for start, rest in items) + "</div>")


def facts(pairs: Iterable[tuple[str, str]]) -> None:
    """Ряд показателей: подпись и число."""
    items = "".join(f"<div><dt>{escape(name)}</dt><dd>{escape(value)}</dd></div>" for name, value in pairs)
    html(f'<dl class="t-facts">{items}</dl>')


def score(assessment: Assessment, *, small: bool = False) -> str:
    """Крупная оценка и её уровень."""
    kind = "t-level small" if small else "t-level"
    return (f'<span class="{kind}" style="color:{TEXT[assessment.level]}">'
            f"<b>{assessment.score}</b> из 100, {assessment.level.lower()} риск</span>")


def reasons(assessment: Assessment) -> str:
    """Причины оценки. Слева баллы: вместе они дают скор."""
    rows = [
        f"<li><b>{f'+{points}' if points else '&lt; 1'}</b>"
        f"<span>{escape(signal.text)}<small>{escape(signal.name)}</small></span></li>"
        for signal, points in assessment.contributions()
    ]
    if not rows:
        rows = [f"<li><b>0</b><span>{escape(reason)}</span></li>" for reason in assessment.reasons]
    return f'<ul class="t-reasons">{"".join(rows)}</ul>'


def levels_bar(counts: dict[str, int]) -> str:
    """Полоса: сколько операций в каждом уровне риска."""
    ranges = {HIGH: "высокий риск, 70–100", MEDIUM: "средний, 40–69", LOW: "низкий, 0–39"}
    bar = "".join(f'<span style="flex:{count} 0 0;background:{FILL[level]}"></span>'
                  for level, count in counts.items() if count)
    key = "".join(
        f'<span><i style="background:{FILL[level]}"></i>'
        f'<b class="t-num">{text.number(count)}</b> {ranges[level]}</span>' for level, count in counts.items())
    return f'<div class="t-bar">{bar}</div><div class="t-key">{key}</div>'


# Streamlit объявляет любую страницу английской. Ставим русский язык, чтобы его верно читали программы экранного
# доступа, и запрещаем перевод в браузере: он подменяет текст, и страница перестаёт обновляться.
RUSSIAN_PAGE = "<script>document.documentElement.lang = 'ru'; document.documentElement.translate = false</script>"


def footer() -> None:
    """Одинаковая подпись внизу каждой страницы."""
    st.html(f'<div class="t-foot">{DISCLAIMER}. Решение всегда принимает человек.</div>{RUSSIAN_PAGE}',
            unsafe_allow_javascript=True)
