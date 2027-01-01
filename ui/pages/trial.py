"""Страница «Испытание»: можно спрятать в файл схему или сдвинуть пороги и увидеть, что ответит система."""

import streamlit as st

from ui import hiding, shifting, state

PARTS = {"Спрятать схему": hiding.show, "Сдвинуть пороги": shifting.show}

st.title("Испытайте систему сами")
part = st.segmented_control("Что сделать", list(PARTS), label_visibility="collapsed",
                            **state.keep("trial_part", list(PARTS)))
PARTS[part or next(iter(PARTS))]()
