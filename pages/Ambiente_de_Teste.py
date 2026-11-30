"""Entrada do laboratório PRISMA: cópia integral consultiva do Farol M3 com PyDeck.

As fontes são as mesmas do Farol de produção, sem escrita nos bancos
operacionais. As permissões de ambos os módulos são exigidas.
"""
from pathlib import Path
import runpy

import streamlit as st
from auth import exigir_acesso_modulo

st.set_page_config(
    page_title="Farol PyDeck — Ambiente de Teste",
    page_icon="🧪",
    layout="wide",
    initial_sidebar_state="expanded",
)

exigir_acesso_modulo("teste")
exigir_acesso_modulo("3")

# Descarta exclusivamente as sessões dos protótipos antigos inativos.
for chave in list(st.session_state.keys()):
    if chave.startswith("farol_v3_teste_") or chave.startswith("pydeck_teste_"):
        del st.session_state[chave]

copia = Path(__file__).resolve().parents[1] / "laboratorio" / "farol_pydeck_m3_completo.py"
if not copia.is_file():
    st.error("A cópia experimental do Farol não foi localizada.")
    st.stop()
runpy.run_path(str(copia), run_name="__main__")
