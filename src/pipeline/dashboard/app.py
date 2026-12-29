"""The dashboard's entry point: the list of pages. Each page is a script of its own.

    uv run streamlit run src/pipeline/dashboard/app.py
"""

import streamlit as st

st.set_page_config(page_title="Stock research", layout="wide")
st.navigation([
    st.Page("price_matrix.py", title="Price matrix", icon=":material/grid_on:", default=True),
    st.Page("shipping.py", title="Shipping network", icon=":material/directions_boat:"),
    st.Page("supply_chain.py", title="Supply chain map", icon=":material/public:"),
    st.Page("explore.py", title="Explore", icon=":material/scatter_plot:"),
    st.Page("tests.py", title="Lead-lag tests", icon=":material/science:"),
    st.Page("status.py", title="State of the data", icon=":material/database:"),
]).run()
st.sidebar.caption("For your own research. Nothing here is advice to buy or sell.")
