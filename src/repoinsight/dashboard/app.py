"""Streamlit entry point: `repoinsight dashboard` (or `streamlit run` on this file).

The dashboard reads the platform database and only writes one thing: new analysis
requests, which the worker picks up. It never calls GitHub or SonarQube itself and
holds no tokens. Each page is a file in `routes/` rendering a function from `views`.
"""

import streamlit as st

st.set_page_config(page_title="RepoInsight", page_icon=":material/insights:", layout="wide")
st.navigation(
    [
        st.Page("routes/analyze.py", title="Analyze", icon=":material/add_circle:", default=True),
        st.Page("routes/report.py", title="Report", icon=":material/description:"),
        st.Page("routes/compare.py", title="Compare", icon=":material/compare:"),
        st.Page("routes/history.py", title="History", icon=":material/timeline:"),
    ]
).run()
