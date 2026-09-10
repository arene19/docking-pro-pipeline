"""Streamlit-free helpers shared by the FastAPI layer and optional Streamlit UI.

API and React ship paths must import from this package (or other non-``ui``
packages), never from ``docking_pro.ui`` — those modules may pull in Streamlit.
Thin re-exports under ``docking_pro.ui`` keep the Streamlit app working until
it is deleted.
"""
