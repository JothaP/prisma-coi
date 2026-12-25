"""IOR V0.1. Acesso experimental somente a administradores autorizados."""
from datetime import timedelta
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

from auth import exigir_acesso_modulo, tem_acesso_modulo
from ior_core import (
    INICIO_BASE, FIM_BASE, FUSO, filtrar_eventos, ler_eventos_csv, eventos_abastecimento, normalizar,
    proximos, resumo_rec, coordenadas_validas, contar_rec_eventos,
)
from ior_dados import consultar_reclamacoes

st.set_page_config(page_title="IOR | PRISMA", layout="wide")
exigir_acesso_modulo("teste")
if st.session_state.get("perfil") != "admin":
    st.error("Nesta fase de testes, a IOR é restrita aos administradores.")
    st.stop()

if st.sidebar.button("Retornar ao Ambiente de Teste", use_container_width=True):
    st.switch_page("pages/Ambiente_de_Teste_Central.py")

st.title("Inteligência Operacional Regional")
st.caption("IOR V0.1.1 · Histórico de abastecimento e subsídios à investigação operacional")

@st.cache_data(ttl=300, show_spinner=False, max_entries=12)
def carregar_rec(inicio, fim, cidade):
    return consultar_reclamacoes(inicio, fim, cidade)


ARQUIVO_EVENTOS = Path(__file__).resolve().parents[1] / "dados" / "ior_eventos_historicos.csv"


@st.cache_data(ttl=300, show_spinner=False, max_entries=4)
def carregar_eventos(caminho, versao):
    # A data de modificação invalida o cache quando a base versionada muda.
    return ler_eventos_csv(Path(caminho).read_bytes())

# A base inicial cobre exclusivamente Teresina; outras cidades entram mediante carga validada.
cidade = st.sidebar.selectbox("Município", ["TERESINA"], format_func=lambda s: s.title())
periodo = st.sidebar.date_input("Período de análise", (INICIO_BASE, FIM_BASE),
                              min_value=INICIO_BASE, max_value=FIM_BASE, format="DD/MM/YYYY")
if not isinstance(periodo, (tuple, list)) or len(periodo) != 2:
    st.info("Selecione as duas datas do período.")
    st.stop()
inicio, fim = periodo
if inicio > fim:
    st.warning("Selecione um período válido.")
    st.stop()
if st.sidebar.button("Atualizar consulta", use_container_width=True):
    carregar_rec.clear()
    carregar_eventos.clear()
    st.rerun()

try:
    with st.spinner("Consultando histórico de reclamações..."):
        # Catálogo fixo da carga inicial para manter reconhecimento de bairros em períodos menores.
        base = carregar_rec(INICIO_BASE, FIM_BASE, cidade)
except Exception:
    st.error("Não foi possível consultar a base histórica restrita. Tente novamente ou verifique a conexão do Supabase.")
    st.stop()

bairros = sorted(base.bairro.dropna().unique().tolist())
bairro = st.sidebar.selectbox("Bairro / localidade", [""] + bairros,
                              format_func=lambda s: s.title() if s else "Todo o município")
dias = base.emitido_em.dt.date
rec = base[(dias >= inicio) & (dias <= fim)].copy()
if bairro:
    rec = rec[rec.bairro.eq(bairro)].copy()

st.sidebar.divider()
st.sidebar.caption("Bases históricas")
st.sidebar.success("Reclamações · Supabase restrito")
st.sidebar.caption("01/08–25/12/2026 · Último dia parcial")
eventos = None
try:
    historico_eventos = carregar_eventos(str(ARQUIVO_EVENTOS), ARQUIVO_EVENTOS.stat().st_mtime_ns)
    eventos = eventos_abastecimento(historico_eventos)
    st.sidebar.success("Eventos · GitHub (carregamento automático)")
    st.sidebar.caption(
        (f"{len(historico_eventos):,} registros históricos · "
         f"{len(eventos):,} de abastecimento").replace(",", ".")
    )
except Exception:
    st.sidebar.error("Base histórica de eventos indisponível. Atualize a consulta ou verifique o arquivo versionado.")
st.sidebar.caption("Nenhuma série de pressão é armazenada. Cadastro de equipamentos compartilhado com o PRISMA.")

e = None
e_geral = None
if eventos is not None:
    e_geral = filtrar_eventos(eventos, inicio, fim, cidade, None, bairros)
    e = e_geral
    if bairro:
        e = e_geral[e_geral.bairros_reconhecidos.map(lambda bs: normalizar(bairro) in bs)].copy()

def fmt(n):
    return f"{int(n):,}".replace(",", ".")

def indicadores(rec, e):
    r = resumo_rec(rec)
    cols = st.columns(4)
    cols[0].metric("Reclamações (O.S.)", fmt(r["reclamacoes"]))
    cols[1].metric("Matrículas reincidentes", fmt(r["reincidentes"]), help="Ao menos 2 O.S. no período e recorte.")
    cols[2].metric("Matrículas distintas", fmt(r["matriculas"]))
    cols[3].metric("Eventos não cancelados", fmt((~e.cancelado).sum()) if e is not None else "—")
    if e is not None:
        st.caption("Eventos são registros operacionais, não confirmação de desabastecimento. Cancelados ficam fora dos indicadores.")
    else:
        st.caption("Base de eventos indisponível: indicador indisponível, não zero.")

def tabela_eventos(d):
    if d.empty:
        st.info("Nenhum evento da base histórica corresponde ao recorte.")
        return
    view = d[["id", "inicio", "fim", "previsto", "ativo", "servico", "status", "areas"]].copy()
    view["O.S. coincidentes*"] = contar_rec_eventos(d, rec)
    for col in ["inicio", "fim", "previsto"]:
        view[col] = view[col].map(lambda x: x.strftime("%d/%m/%Y %H:%M") if pd.notna(x) else "—")
    view = view.rename(columns={"id":"Evento", "inicio":"Início", "fim":"Término real",
         "previsto":"Previsão", "ativo":"Ativo", "servico":"Serviço", "status":"Status", "areas":"Áreas informadas"})
    st.dataframe(view, hide_index=True, use_container_width=True)
    st.caption("* O.S. no recorte, em localidades reconhecidas e entre início e término real. Sem duração ou localidade reconhecida: indisponível. Não implica causalidade.")

def grafico_reclamacoes(rec):
    s = rec.assign(Dia=rec.emitido_em.dt.date).groupby("Dia").size()
    dias = pd.date_range(inicio, fim, freq="D").date
    return s.reindex(dias, fill_value=0).rename_axis("Dia").reset_index(name="Reclamações")

def cadastro(tipo):
    if not tem_acesso_modulo("5"):
        st.warning("Acesso ao cadastro de equipamentos não autorizado.")
        return None
    try:
        from cadastro_equipamentos import carregar
        return carregar(tipo)
    except Exception:
        st.warning("Não foi possível acessar o cadastro compartilhado de equipamentos.")
        return None

def candidatos(rec, tipo, rotulo, raio):
    cad = cadastro(tipo)
    if cad is None:
        return
    p = proximos(cad, rec, cidade, raio)
    if p.empty:
        st.info(f"Não há {rotulo.lower()} cadastrados com posição válida ou reclamações georreferenciadas no recorte.")
        return
    perto = p[p["Reclamações no raio"] > 0]
    st.metric(f"{rotulo} no raio", len(perto))
    if perto.empty:
        st.info("Nenhum equipamento dentro da distância selecionada. Os mais próximos são mostrados como referência.")
    st.dataframe((perto if not perto.empty else p).head(30), hide_index=True, use_container_width=True)
    st.caption(f"Distância geográfica mínima até uma O.S. no recorte; raio de {raio} m. Não é evidência de vínculo hidráulico.")

secao = st.radio("Visão", ["Panorama regional", "Histórico de ativos", "Linha do tempo", "Investigação de loggers"],
                horizontal=True, label_visibility="collapsed")
st.markdown("**" + (bairro.title() if bairro else cidade.title()) + "** · " +
            inicio.strftime("%d/%m/%Y") + " a " + fim.strftime("%d/%m/%Y"))
indicadores(rec, e)

if secao == "Panorama regional":
    st.subheader("Evolução das reclamações")
    g = grafico_reclamacoes(rec)
    st.plotly_chart(px.line(g, x="Dia", y="Reclamações", color_discrete_sequence=["#0027BD"]),
                    use_container_width=True)
    esquerda, direita = st.columns([3, 2])
    with esquerda:
        st.subheader("Localidades mais afetadas")
        tab = rec.groupby("bairro").size().rename("O.S.").reset_index().rename(columns={"bairro":"Bairro"})
        if e_geral is not None:
            ec = e_geral[~e_geral.cancelado]
            counts = {}
            for bs in ec.bairros_reconhecidos:
                for b in bs:
                    counts[b] = counts.get(b, 0) + 1
            if not bairro:
                nomes = {normalizar(x): x for x in bairros}
                sem_os = [nomes.get(b, b) for b in counts if b not in set(tab.Bairro.map(normalizar))]
                if sem_os:
                    tab = pd.concat([tab, pd.DataFrame({"Bairro":sem_os,"O.S.":0})], ignore_index=True)
            tab["Eventos (nome citado)"] = tab.Bairro.map(lambda b: counts.get(normalizar(b), 0))
        ordem = "O.S."
        if "Eventos (nome citado)" in tab:
            ordem = st.radio("Ordenar localidades por", ["O.S.", "Eventos (nome citado)"], horizontal=True)
        st.dataframe(tab.sort_values(ordem, ascending=False), hide_index=True, use_container_width=True)
        if e is not None:
            st.caption("Correspondências por nome citado; um evento pode mencionar várias localidades. Sem vinculação hidráulica.")
    with direita:
        st.subheader("Situação das O.S.")
        status = rec.status.value_counts().rename_axis("Situação").reset_index(name="O.S.")
        st.dataframe(status, hide_index=True, use_container_width=True)
        st.caption("Inclui canceladas: demanda registrada não equivale a ocorrência confirmada.")
        if e_geral is not None:
            st.metric("Eventos sem bairro reconhecido no município", int((~e_geral.cancelado & e_geral.bairros_reconhecidos.map(lambda x:not x)).sum()))
    if bairro:
        st.subheader("Ativos próximos às reclamações")
        raio = st.select_slider("Raio de busca (m)", [250, 500, 750, 1000, 1500, 2000], value=750, key="ior_raio_ativos")
        candidatos(rec, "pocos", "Poços", raio)
    else:
        st.info("Selecione um bairro para consultar os poços e loggers mais próximos das reclamações.")

elif secao == "Histórico de ativos":
    st.subheader("Recorrência de eventos por ativo")
    if e is None:
        st.info("Base histórica de eventos indisponível. Atualize a consulta.")
    else:
        ativo = e[~e.cancelado & e.ativo.str.strip().ne("")].copy()
        ativo["codigo"] = ativo.ativo.map(normalizar)
        ativo["duracao_h"] = (ativo.fim - ativo.inicio).dt.total_seconds() / 3600
        ativo.loc[ativo.duracao_h < 0, "duracao_h"] = None
        rank = ativo.groupby("codigo").agg(Identificação=("ativo", "first"), Eventos=("id", "nunique"), Dias=("inicio", lambda x: x.dt.date.nunique()),
                                         Horas=("duracao_h", "sum"), Com_termino=("duracao_h", "count")).reset_index()
        rank.loc[rank.Com_termino == 0, "Horas"] = None
        rank["Horas"] = rank.Horas.round(2)
        rank = rank.rename(columns={"codigo":"Chave", "Dias":"Dias com evento", "Horas":"Horas registradas*",
                                    "Com_termino":"Eventos com duração válida"})
        cad = cadastro("pocos")
        if cad is not None:
            codigos = set(cad.IDENTIFICACAO_ATIVO.map(normalizar))
            rank["No cadastro de poços"] = rank.Chave.map(lambda x: "Sim" if x in codigos else "Não identificado")
        st.dataframe(rank.drop(columns="Chave").sort_values(["Eventos","Dias com evento"], ascending=False), hide_index=True, use_container_width=True)
        st.caption("* Soma de duração individual com início e término real válidos; não representa horas de indisponibilidade sem sobreposição.")
        st.metric("Eventos não cancelados sem código de ativo", int((~e.cancelado & e.ativo.str.strip().eq("")).sum()))
        codigo = st.selectbox("Consultar ativo", [""] + sorted(rank.Chave.tolist()),
                              format_func=lambda x:rank.set_index("Chave").Identificação.get(x, x) if x else "Selecione")
        if codigo:
            detalhe = ativo[ativo.codigo.eq(codigo)].sort_values("inicio", ascending=False)
            st.write("**Tipos de serviço**")
            st.dataframe(detalhe.servico.value_counts().rename_axis("Serviço").reset_index(name="Eventos"), hide_index=True)
            tabela_eventos(detalhe)

elif secao == "Linha do tempo":
    st.subheader("Eventos e reclamações no tempo")
    g = grafico_reclamacoes(rec)
    if e is not None:
        starts = e[~e.cancelado].assign(Dia=lambda x:x.inicio.dt.date).groupby("Dia").size()
        g["Eventos iniciados"] = g.Dia.map(starts).fillna(0).astype(int)
        fig = px.bar(g, x="Dia", y="Reclamações", color_discrete_sequence=["#0027BD"])
        # Eixo próprio para eventos, sem comparar magnitudes incompatíveis.
        fig.add_scatter(x=g.Dia, y=g["Eventos iniciados"], name="Eventos iniciados", mode="lines+markers", yaxis="y2", line={"color":"#00877C"})
        fig.update_layout(yaxis2={"title":"Eventos iniciados","overlaying":"y","side":"right","rangemode":"tozero"}, showlegend=True)
        st.plotly_chart(fig, use_container_width=True)
        st.caption("Coincidência temporal e territorial é uma evidência para investigação, não uma relação causal comprovada. Eventos iniciados antes do recorte só entram na lista se houver término real no período.")
        st.subheader("Histórico de eventos")
        incluir = st.checkbox("Incluir cancelados", value=False)
        tabela_eventos(e.sort_values("inicio", ascending=False) if incluir else e[~e.cancelado].sort_values("inicio", ascending=False))
    else:
        st.plotly_chart(px.line(g, x="Dia", y="Reclamações", color_discrete_sequence=["#0027BD"]), use_container_width=True)
        st.info("Base histórica de eventos indisponível para a linha do tempo integrada.")

else:
    st.subheader("Loggers para investigação")
    if not bairro:
        st.info("Selecione um bairro na barra lateral para direcionar os equipamentos que devem ser exportados.")
    else:
        raio = st.select_slider("Raio de busca (m)", [250, 500, 750, 1000, 1500, 2000], value=1000, key="ior_raio_loggers")
        candidatos(rec, "loggers", "Loggers", raio)
        validas = len(coordenadas_validas(rec, cidade))
        st.caption(f"{fmt(validas)} de {fmt(len(rec))} reclamações com coordenadas elegíveis para a busca aproximada.")
        st.write("**Período recomendado de exportação**")
        st.write(f"{inicio:%d/%m/%Y} a {fim:%d/%m/%Y}, ou um intervalo menor ao redor de eventos e picos de reclamação.")
        st.caption("A pressão é analisada sob demanda, sem gravar a série no Supabase.")
        if tem_acesso_modulo("4") and st.toggle("Abrir Análise de Comportamento de Logger", value=False):
            from m8_comportamento_logger import exibir_comportamento
            exibir_comportamento()
