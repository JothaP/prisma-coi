"""PRISMA COI — Módulo 10."""
import streamlit as st
from auth import exigir_acesso_modulo
from pendencias import exibir

st.set_page_config(page_title="Pendências | PRISMA", page_icon="📋",
                   layout="wide", initial_sidebar_state="expanded")
exigir_acesso_modulo("10")
exibir()
