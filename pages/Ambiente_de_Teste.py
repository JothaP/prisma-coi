"""Ambiente de Teste vazio do PRISMA-COI.

Mantém o acesso autorizado e desativa o protótipo antigo do Farol V3.
A limpeza se limita ao estado temporário da sessão de teste: não lê nem
modifica Módulo 3, Supabase, Google Sheets ou qualquer dado de produção.
"""
import streamlit as st

from auth import exigir_acesso_modulo

st.set_page_config(
    page_title="Ambiente de Teste — PRISMA-COI",
    page_icon="🧪",
    layout="wide",
    initial_sidebar_state="collapsed",
)
exigir_acesso_modulo("teste")

# Descarta somente dados temporários da interface experimental desativada.
# Nunca limpar chaves compartilhadas com outros módulos.
for chave in list(st.session_state.keys()):
    if chave.startswith("farol_v3_teste_"):
        del st.session_state[chave]

st.title("🧪 Ambiente de Teste")
st.caption("Ambiente limpo, disponível para novos experimentos.")
