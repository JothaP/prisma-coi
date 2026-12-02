"""Página experimental independente. Não modifica o Farol nem seus dados."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from auth import exigir_acesso_modulo
from cio_core import VERSION, KEYS, complaints, pressure, events, supervisor

st.set_page_config(page_title="CIO — Central de Inteligência Operacional", layout="wide")
exigir_acesso_modulo("teste")
exigir_acesso_modulo("3")

st.title("Central de Inteligência Operacional")
st.caption(f"PRISMA-COI • Laboratório V{VERSION} • Motores analíticos, sem IA generativa")
st.page_link("app.py", label="Retornar ao Hub Central")
st.info("Processamento em memória, sem persistência ou envio a modelos externos. "
        "Use somente bases autorizadas, sem nomes, endereços ou dados pessoais desnecessários.")
st.warning("Protótipo de triagem retrospectiva. Não prevê falhas, não confirma causalidade e não cancela O.S.")

today = pd.Timestamp.now(tz=ZoneInfo("America/Fortaleza")).date()
ref = st.sidebar.date_input("Dia de referência encerrado", today-timedelta(days=1), max_value=today-timedelta(days=1))
start = st.sidebar.date_input("Início da cobertura da base de reclamações", ref-timedelta(days=35), max_value=ref)
complete = st.sidebar.checkbox("Confirmei cobertura completa de reclamações de FA e BP, incluindo dias sem registros")
threshold = st.sidebar.number_input("Limiar de pressão (mca)", min_value=0.0, value=10.0, step=0.5)
freshness = st.sidebar.number_input("Validade da leitura ao fim do dia (horas)", min_value=1, max_value=72, value=24)

specs = {
    "Reclamações": KEYS+["os","data"],
    "Pressão": KEYS+["logger","data","pressao"],
    "Eventos": KEYS+["evento","data"],
}
def load(label, cols):
    with st.expander(label, expanded=True):
        st.caption("Selecione as colunas equivalentes. Datas e horários devem estar no horário local, sem fuso explícito.")
        st.download_button("Modelo CSV", ",".join(cols)+"\n", file_name=label.lower()+".csv", mime="text/csv", key="model_"+label)
        file = st.file_uploader("CSV ou XLSX", type=["csv","xlsx"], key="file_"+label)
        if file is None:
            return None
        if file.size > 25*1024*1024:
            st.error("Limite experimental: 25 MB por base.")
            return None
        try:
            if file.name.lower().endswith(".xlsx"):
                book = pd.ExcelFile(file)
                sheet = st.selectbox("Aba",book.sheet_names,key="sheet_"+label)
                raw = pd.read_excel(book,sheet_name=sheet,dtype=str)
            else:
                try:
                    raw = pd.read_csv(file,sep=None,engine="python",dtype=str,encoding="utf-8-sig")
                except UnicodeDecodeError:
                    file.seek(0)
                    raw = pd.read_csv(file,sep=None,engine="python",dtype=str,encoding="latin1")
            st.caption(f"{len(raw):,} linhas lidas")
            options = [None]+list(raw.columns)
            selected = {}
            for col in cols:
                index = options.index(col) if col in options else 0
                selected[col] = st.selectbox(col,options,index=index,format_func=lambda x: "Selecionar..." if x is None else str(x),key=label+"_"+col)
            if any(v is None for v in selected.values()) or len(set(selected.values())) != len(cols):
                st.caption("Associe uma coluna distinta a cada campo.")
                return None
            return raw[list(selected.values())].rename(columns={v:k for k,v in selected.items()})
        except Exception:
            st.error("Não foi possível ler a base. Confira formato e cabeçalhos.")
            return None

st.subheader("1. Alimentação das fontes")
with st.expander("Critérios e limitações"):
    st.write("Reclamações: uma linha por O.S., somente FA/BP. Compara o dia encerrado com os quatro "
             "mesmos dias da semana anteriores; exige cobertura confirmada e nenhum registro inválido. "
             "Sinal: pelo menos três O.S., o dobro da média e diferença mínima de três.")
    st.write("Pressão: uma linha por leitura, identificação única de logger, pressão em mca; "
             "considera somente última leitura válida até o fim do dia e destaca valores abaixo do limiar.")
    st.write("Eventos: uma linha por registro de evento por localidade e data de ocorrência. "
             "Não infere duração nem impacto hidráulico. O cruzamento é por município e localidade normalizados.")
frames = {label:load(label,cols) for label,cols in specs.items()}
if st.button("Executar análise integrada",type="primary",disabled=all(v is None for v in frames.values())):
    if start > ref:
        st.error("A cobertura começa depois da referência.")
        st.stop()
    try:
        c = pd.DataFrame(columns=KEYS+["reclamacoes","media","status_reclamacoes"])
        p = pd.DataFrame(columns=KEYS+["loggers","recentes","abaixo","ultima_medicao"])
        e = pd.DataFrame(columns=KEYS+["registros_eventos"])
        quality = []
        if frames["Reclamações"] is not None:
            c,n,ok = complaints(frames["Reclamações"],ref,start,complete)
            quality.append(("Reclamações",len(frames["Reclamações"]),n,"Histórico validado pelos critérios" if ok else "Comparação histórica indisponível"))
        if frames["Pressão"] is not None:
            p,n = pressure(frames["Pressão"],ref,threshold,freshness)
            quality.append(("Pressão",len(frames["Pressão"]),n,"Verificar cobertura e horário das leituras"))
        if frames["Eventos"] is not None:
            e,n = events(frames["Eventos"],ref)
            quality.append(("Eventos",len(frames["Eventos"]),n,"Apenas registros na data"))
        for label in specs:
            if frames[label] is None:
                quality.append((label,0,0,"Não fornecida ou não mapeada"))
        result = supervisor(c,p,e)
    except Exception:
        st.error("Falha no processamento. Verifique datas locais, formatos e campos selecionados.")
        st.stop()
    st.subheader("2. Qualidade e cobertura")
    st.dataframe(pd.DataFrame(quality,columns=["Fonte","Linhas importadas","Linhas rejeitadas","Condição"]),hide_index=True)
    st.caption(f"Referência: {ref:%d/%m/%Y}. Campos vazios representam ausência de evidência, não zero.")
    st.subheader("3. Supervisor analítico")
    if result.empty:
        st.warning("Nenhuma localidade elegível para os critérios. Confira as fontes.")
    else:
        a,b,c_metric=st.columns(3)
        a.metric("Localidades avaliadas",len(result))
        b.metric("Investigar",int(result["prioridade"].eq("Priorizar investigação").sum()))
        c_metric.metric("Atenção",int(result["prioridade"].str.startswith("Atenção").sum()))
        st.dataframe(result,hide_index=True,use_container_width=True)
        st.download_button("Exportar diagnóstico agregado",result.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"cio_{ref}.csv",mime="text/csv")
    st.caption("A priorização é heurística, não uma probabilidade de falha. Não substitui validação operacional.")
