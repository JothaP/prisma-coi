"""Ambiente de Teste do PRISMA-COI — espelho consultivo PyDeck do Farol.

Não importa a página de produção, não inicia fluxos de escrita e exige
autorização independente para Ambiente de Teste e Módulo 3.
"""
import streamlit as st
from auth import exigir_acesso_modulo

st.set_page_config(
    page_title="Farol PyDeck — Ambiente de Teste",
    page_icon="🧪",
    layout="wide",
    initial_sidebar_state="expanded",
)
exigir_acesso_modulo("teste")

# Limpa exclusivamente o estado do protótipo V3 DESATIVADO.
for chave in list(st.session_state.keys()):
    if chave.startswith("farol_v3_teste_"):
        del st.session_state[chave]

st.title("🧪 Ambiente de Teste")
from farol_pydeck_teste import renderizar

renderizar()
