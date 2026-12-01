"""Consulta somente leitura ao cadastro de bairros do Módulo 5."""
import json
import gspread
import streamlit as st
from google.oauth2.service_account import Credentials
from ficha_operacional_core import key

SPREADSHEET_ID = "15iN3YEGyxk3l1ZKaHJJp-BvTfVHqpd7gL1GX3RbAKUU"

def extrair_bairros(linhas):
    if not linhas or not linhas[0] or key(linhas[0][0]) != "bairro":
        raise ValueError("Cabeçalho BAIRRO não encontrado no cadastro.")
    nomes={}
    for linha in linhas[1:]:
        if linha and str(linha[0]).strip():
            nome=" ".join(str(linha[0]).split())
            nomes.setdefault(key(nome),nome)
    return sorted(nomes.values(),key=key)

@st.cache_data(ttl=300,show_spinner=False)
def listar_bairros_teresina():
    credentials=Credentials.from_service_account_info(
        json.loads(st.secrets["gcp_json"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    gc=gspread.authorize(credentials)
    ws=gc.open_by_key(SPREADSHEET_ID).worksheet("bairros_teresina")
    return extrair_bairros(ws.get("A:A"))
