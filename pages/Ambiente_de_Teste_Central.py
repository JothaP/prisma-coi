import streamlit as st
from auth import exigir_acesso_modulo, tem_acesso_modulo

st.set_page_config(page_title="Ambiente de Teste | PRISMA", layout="wide")
exigir_acesso_modulo("teste")

if st.sidebar.button("Retornar ao Menu principal"):
    st.switch_page("app.py")

st.title("Ambiente de Teste")
st.caption("Funcionalidades experimentais, separadas dos módulos homologados.")
a, b = st.columns(2)
with a:
    with st.container(border=True):
        st.subheader("Farol Operacional")
        st.write("Ambiente de testes existente do Farol.")
        if st.button("Acessar Farol", disabled=not tem_acesso_modulo("3"), use_container_width=True):
            st.switch_page("pages/Ambiente_de_Teste.py")
with b:
    with st.container(border=True):
        st.subheader("Inteligência Operacional Regional")
        st.write("Histórico territorial, eventos recorrentes e investigação de ativos e loggers.")
        st.caption("V0.1 · Acesso experimental restrito à administração")
        if st.button("Acessar IOR", disabled=st.session_state.get("perfil") != "admin", type="primary", use_container_width=True):
            st.switch_page("pages/IOR_Teste.py")
