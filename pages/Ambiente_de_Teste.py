"""Laboratório de consulta do PRISMA."""
from pathlib import Path
import runpy

import streamlit as st
from auth import exigir_acesso_modulo, tem_acesso_modulo

st.set_page_config(
    page_title="PRISMA — Ambiente de Teste",
    page_icon="🧪",
    layout="wide",
    initial_sidebar_state="expanded",
)

exigir_acesso_modulo("teste")
opcoes = {
    "3": ("03 · Farol Operacional", "farol_pydeck_m3_completo.py"),
    "7": ("07 · Relatórios Integrados", "relatorios_integrados_m7.py"),
}
permitidos = [m for m in opcoes if tem_acesso_modulo(m)]
if not permitidos:
    st.warning("Sem acesso aos módulos disponíveis para teste.")
    st.page_link("app.py", label="Voltar ao Hub Central")
    st.stop()
escolha = st.radio("Ambiente de Teste", permitidos, horizontal=True,
                   format_func=lambda m: opcoes[m][0], key="laboratorio_modulo")
exigir_acesso_modulo(escolha)

# Descarta exclusivamente as sessões dos protótipos antigos inativos.
for chave in list(st.session_state.keys()):
    if chave.startswith("farol_v3_teste_") or chave.startswith("pydeck_teste_"):
        del st.session_state[chave]

copia = Path(__file__).resolve().parents[1] / "laboratorio" / opcoes[escolha][1]
if not copia.is_file():
    st.error("A cópia experimental do módulo não foi localizada.")
    st.stop()
runpy.run_path(str(copia), run_name="__main__")
