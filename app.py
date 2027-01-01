"""TRACE Lite: помощник антифрод-аналитика. Запуск: streamlit run app.py"""

import streamlit as st

from ui import state, style, widgets

st.set_page_config(page_title="TRACE Lite", page_icon="static/icon.svg", layout="wide")
st.logo("static/logo.svg", size="large")
style.html(style.CSS)

page = st.navigation(
    [
        st.Page("ui/pages/data.py", title="Данные", default=True),
        st.Page("ui/pages/risks.py", title="Риски", url_path="risks"),
        st.Page("ui/pages/graph.py", title="Граф", url_path="graph"),
        st.Page("ui/pages/plan.py", title="План", url_path="plan"),
        st.Page("ui/pages/trial.py", title="Испытание", url_path="trial"),
        st.Page("ui/pages/method.py", title="Метод", url_path="method"),
    ],
    position="top",
)
if problem := state.marks_error():
    st.warning(problem)
if page.url_path != "trial":
    widgets.trial_reminder()
page.run()
style.footer()
