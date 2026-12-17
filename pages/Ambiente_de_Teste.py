"""Entrada do Ambiente de Teste do PRISMA."""
import streamlit as st
from auth import exigir_acesso_modulo

st.set_page_config(page_title="Ambiente de Teste | PRISMA", page_icon="🧪", layout="wide")
exigir_acesso_modulo("teste")

if st.button("⬅️ Voltar ao Menu Principal", key="laboratorio_voltar_menu"):
    st.switch_page("app.py")

st.title("🧪 Ambiente de Teste")
st.info("Nenhum módulo em teste no momento.")
