"""PRISMA-COI | Módulo 4.6 — Validação de Serviços.

Estrutura inicial da ferramenta. Nenhuma validação, classificação, leitura ou
alteração de dados é realizada até serem definidos os requisitos operacionais.
"""
import streamlit as st

from auth import exigir_acesso_modulo, verificar_autenticacao


st.set_page_config(
    page_title="Validação de Serviços | PRISMA-COI",
    page_icon="✅",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Usa exatamente a autorização do Módulo 4, sem permissões paralelas.
exigir_acesso_modulo("4")
if not verificar_autenticacao():
    st.warning("Sessão não iniciada ou expirada.")
    if st.button("Ir para o Login", key="vs_ir_login"):
        st.switch_page("app.py")
    st.stop()


with st.sidebar:
    st.markdown("### ✅ Validação de Serviços")
    st.caption("Módulo 4 · Ferramentas Operacionais")
    st.divider()
    if st.button(
        "⬅️ Voltar às Ferramentas Operacionais",
        use_container_width=True,
        key="vs_voltar_ferramentas",
    ):
        st.switch_page("pages/4_Ferramentas_Operacionais.py")
    if st.button(
        "🏠 Menu Principal",
        use_container_width=True,
        key="vs_voltar_menu",
    ):
        st.switch_page("app.py")

st.title("✅ Validação de Serviços")
st.caption("Ferramentas Operacionais · Módulo 4.6")

st.info(
    "Ferramenta em estruturação. O fluxo, os critérios de validação "
    "e as fontes de dados serão definidos antes de habilitar o processamento."
)
st.markdown(
    "Esta é a área dedicada à nova ferramenta. Ainda não existe validação "
    "automatizada, aprovação, reprovação ou gravação de serviços nesta página."
)
