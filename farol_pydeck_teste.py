"""Espelho consultivo do Farol M3 no Ambiente de Teste — mapa PyDeck/WebGL.

Consulta EXATAMENTE a fonte PONTOS e EVENTOS do M3, as correções
geográficas e os cadastros locais. As fichas são consultadas somente na
visualização opcional. Nenhuma rotina executa escrita, RPC, atualização,
limpeza ou gravação de sessão nos sistemas de produção.
"""
from __future__ import annotations

from datetime import datetime
from html import escape as escapar
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo
import math

import folium
import gspread
import pandas as pd
import pydeck as pdk
import streamlit as st
from streamlit_folium import st_folium

from farol_coordenadas_os import (
    NOME_ABA as ABA_CORRECOES, aplicar_correcoes, interpretar_historico,
)
from farol_regionais_api import (
    PLANILHA_CADASTROS_COI, ABA_MUNICIPIOS_REGIONAIS,
    mapa_regionais_de_linhas, regional_da_concentracao_api,
)
from farol_v3_fontes_m3 import (
    ABA_PONTOS, _exigir_permissao_m3, _valores_aba,
    _linhas_com_cabecalho, _cliente_sheets_readonly, _identificador_planilha,
    ler_eventos_m3,
)
from farol_v3_nucleo_teste import normalizar as normalizar_texto
from farol_pydeck_nucleo_teste import (
    COLUNAS_PONTOS, validar_pontos, filtrar_periodo,
    criar_concentracoes, ordenar_os_proximas, RAIO_M3, MIN_OS_M3,
)
from integracao_acompanhamento_producao import (
    listar_vinculos, dados_acompanhamento, chave_concentracao,
)

RAIZ = Path(__file__).resolve().parent
FUSO = ZoneInfo("America/Fortaleza")
CHAVE_PREF = "pydeck_teste_"
CAMADAS = ("O.S.", "Concentrações", "Poços", "Loggers")
LIMITE_FOLIUM = 3500


@st.cache_data(ttl=90, show_spinner=False, max_entries=2)
def ler_pontos_espelho():
    """Planilha do próprio Farol, usando credenciais readonly do teste."""
    _exigir_permissao_m3()
    cabecalho, linhas = _linhas_com_cabecalho(_valores_aba(ABA_PONTOS))
    if not cabecalho:
        return pd.DataFrame(columns=COLUNAS_PONTOS)
    return pd.DataFrame(linhas, columns=cabecalho).fillna("")


@st.cache_data(ttl=90, show_spinner=False, max_entries=2)
def ler_correcoes_espelho():
    """Lê o histórico das correções do M3, sem criar/atualizar abas."""
    _exigir_permissao_m3()
    planilha = _cliente_sheets_readonly().open_by_key(_identificador_planilha())
    try:
        linhas = planilha.worksheet(ABA_CORRECOES).get_all_values()
    except gspread.WorksheetNotFound:
        return {}
    return interpretar_historico(linhas)


@st.cache_data(ttl=300, show_spinner=False, max_entries=2)
def ler_regionais_espelho():
    """Cadastro real do Módulo 5, somente leitura."""
    _exigir_permissao_m3()
    planilha = _cliente_sheets_readonly().open_by_key(PLANILHA_CADASTROS_COI)
    valores = planilha.worksheet(ABA_MUNICIPIOS_REGIONAIS).get_all_values()
    return mapa_regionais_de_linhas(valores)


@st.cache_data(ttl=300, show_spinner=False, max_entries=4)
def ler_ativos_espelho(nome):
    """Mesmos arquivos versionados usados pelo Módulo 3."""
    if nome not in ("pocos", "loggers"):
        raise ValueError("Cadastro não autorizado.")
    caminho = RAIZ / "dados" / (nome + ".csv")
    return pd.read_csv(
        caminho, dtype=str, encoding="utf-8-sig",
        keep_default_na=False,
    )


def chave_os(row):
    numero = normalizar_texto(row.get("Nº da O.S", ""))
    return "OS:" + numero if numero else ""


def carregar_pontos_corrigidos():
    base = validar_pontos(ler_pontos_espelho())
    correcoes = ler_correcoes_espelho()
    return aplicar_correcoes(base, correcoes, chave_os)


def _pontos_geograficos(df, prefixo=""):
    """Geometria mínima para o navegador, sem copiar DataFrames completos."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["latitude", "longitude", "titulo", "subtitulo", "cor"])
    col_lat = "Latitude" if not prefixo else "LATITUDE"
    col_lon = "Longitude" if not prefixo else "LONGITUDE"
    if col_lat not in df or col_lon not in df:
        return pd.DataFrame(columns=["latitude", "longitude", "titulo", "subtitulo", "cor"])
    from farol_v3_nucleo_teste import numero_coord
    valores = df.copy()
    valores["latitude"] = valores[col_lat].map(lambda x: numero_coord(x, latitude=True))
    valores["longitude"] = valores[col_lon].map(lambda x: numero_coord(x, latitude=False))
    return valores.dropna(subset=["latitude", "longitude"]).reset_index(drop=True)


def _os_para_mapa(df):
    pontos = _pontos_geograficos(df)
    if pontos.empty:
        return pontos
    servicos = pontos["Serviço Executado"].fillna("").astype(str)
    laranja = servicos.str.contains("146005", case=False, regex=False)
    pontos["cor"] = [
        [238, 139, 42, 200] if info else [32, 105, 214, 190]
        for info in laranja
    ]
    pontos["titulo"] = "O.S. " + pontos["Nº da O.S"].fillna("").astype(str)
    pontos["subtitulo"] = (
        pontos["Cidade"].fillna("").astype(str) + " · "
        + pontos["Bairro"].fillna("").astype(str)
    )
    pontos["tipo"] = "OS"
    return pontos


def _ativo_para_mapa(df, tipo):
    pontos = _pontos_geograficos(df, prefixo="ATIVO")
    if pontos.empty:
        return pontos
    pontos["titulo"] = pontos.get("IDENTIFICACAO_ATIVO", pd.Series("", index=pontos.index))
    pontos["subtitulo"] = pontos.get("MUNICIPIO", pd.Series("", index=pontos.index))
    pontos["tipo"] = tipo
    pontos["cor"] = [[2, 152, 169, 220] if tipo == "POCO"
                      else [238, 144, 28, 220] for _ in range(len(pontos))]
    return pontos


def _concentracao_para_mapa(concentracoes):
    if concentracoes.empty:
        return pd.DataFrame(columns=["latitude", "longitude"])
    df = concentracoes.copy()
    df["latitude"] = df["LATITUDE"].astype(float)
    df["longitude"] = df["LONGITUDE"].astype(float)
    df["titulo"] = df["ID_CONCENTRACAO"]
    df["subtitulo"] = df["QTD_OS"].astype(str) + " O.S. · " + df["BAIRROS"]
    df["tipo"] = "CONCENTRACAO"
    return df


def _centro_e_zoom(pontos, foco=None):
    if foco:
        return pdk.ViewState(
            latitude=float(foco[0]), longitude=float(foco[1]), zoom=14.7, pitch=0,
        )
    if pontos.empty:
        return pdk.ViewState(latitude=-5.09, longitude=-42.80, zoom=11.8, pitch=0)
    lat1, lat2 = float(pontos["latitude"].min()), float(pontos["latitude"].max())
    lon1, lon2 = float(pontos["longitude"].min()), float(pontos["longitude"].max())
    alcance = max(lat2 - lat1, (lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2)))
    zoom = max(3.0, min(14.7, math.log2(35 / max(alcance, .002))))
    return pdk.ViewState(
        latitude=(lat1 + lat2) / 2,
        longitude=(lon1 + lon2) / 2,
        zoom=zoom, pitch=0,
    )


def montar_pydeck(os_mapa, concentracoes, pocos, loggers, camadas, raio, foco=None):
    """Camadas nativas GPU; não utiliza Folium nem IFrame para o mapa principal."""
    layers = []
    centros = _concentracao_para_mapa(concentracoes)
    if "O.S." in camadas and not os_mapa.empty:
        layers.append(pdk.Layer(
            "ScatterplotLayer", os_mapa, id="os_pydeck",
            get_position="[longitude, latitude]", get_fill_color="cor",
            get_radius=23, radius_min_pixels=3, radius_max_pixels=11,
            pickable=True, auto_highlight=True,
            opacity=.9,
        ))
    if "Concentrações" in camadas and not centros.empty:
        layers.append(pdk.Layer(
            "ScatterplotLayer", centros, id="raios_pydeck",
            get_position="[longitude, latitude]",
            get_radius=int(raio), radius_min_pixels=0,
            filled=True, stroked=True, get_fill_color=[138, 61, 210, 25],
            get_line_color=[111, 49, 183, 165],
            line_width_min_pixels=2, pickable=False,
        ))
        layers.append(pdk.Layer(
            "ScatterplotLayer", centros, id="concentracoes_pydeck",
            get_position="[longitude, latitude]",
            get_radius=58, radius_min_pixels=8,
            radius_max_pixels=16, get_fill_color=[111, 49, 183, 245],
            get_line_color=[255, 255, 255], stroked=True,
            line_width_min_pixels=2, pickable=True, auto_highlight=True,
        ))
    for visivel, dados, layer_id, tamanho in (
        ("Poços", pocos, "pocos_pydeck", 40),
        ("Loggers", loggers, "loggers_pydeck", 30),
    ):
        if visivel in camadas and dados is not None and not dados.empty:
            layers.append(pdk.Layer(
                "ScatterplotLayer", dados, id=layer_id,
                get_position="[longitude, latitude]", get_radius=tamanho,
                radius_min_pixels=5, radius_max_pixels=13,
                get_fill_color="cor", pickable=True, auto_highlight=True,
            ))
    ponto_referencia = (
        os_mapa if not os_mapa.empty
        else centros if not centros.empty
        else pocos if not pocos.empty
        else loggers
    )
    return pdk.Deck(
        layers=layers,
        initial_view_state=_centro_e_zoom(ponto_referencia, foco),
        map_style=None,
        tooltip={"html": "<b>{titulo}</b><br/>{subtitulo}",
                 "style": {"backgroundColor": "#12213e", "color": "white"}},
    )


def montar_folium(os_mapa, concentracoes, pocos, loggers, camadas, raio, foco=None):
    """Controle: mesmas observações e coordenadas do PyDeck, tecnologia Leaflet."""
    todos = _concentracao_para_mapa(concentracoes)
    referencia = os_mapa if not os_mapa.empty else todos
    if referencia.empty:
        centro = (-5.09, -42.80)
    else:
        centro = (float(referencia["latitude"].mean()),
                  float(referencia["longitude"].mean()))
    m = folium.Map(
        location=list(foco or centro), zoom_start=14 if foco else 12,
        tiles="OpenStreetMap", prefer_canvas=True,
    )
    if "O.S." in camadas:
        fg = folium.FeatureGroup(name="O.S.", show=True)
        for r in os_mapa.itertuples():
            cor = "#ee8b2a" if r.cor[0] == 238 else "#2069d6"
            folium.CircleMarker(
                [r.latitude, r.longitude], radius=4,
                color=cor, fill=True, fill_opacity=.85,
                tooltip=escapar(str(r.titulo)),
            ).add_to(fg)
        fg.add_to(m)
    if "Concentrações" in camadas:
        fg = folium.FeatureGroup(name="Concentrações", show=True)
        for c in todos.itertuples():
            folium.Circle(
                [c.latitude, c.longitude], radius=int(raio),
                color="#7a35c8", fill=True, fill_opacity=.08,
            ).add_to(fg)
            folium.CircleMarker(
                [c.latitude, c.longitude], radius=8,
                color="#7131b7", fill=True, fill_opacity=.9,
                tooltip=escapar(str(c.titulo)),
            ).add_to(fg)
        fg.add_to(m)
    for nome, dados, cor in (
        ("Poços", pocos, "#0298a9"), ("Loggers", loggers, "#ee901c")
    ):
        if nome not in camadas or dados.empty:
            continue
        fg = folium.FeatureGroup(name=nome, show=True)
        for r in dados.itertuples():
            folium.CircleMarker(
                [r.latitude, r.longitude], radius=5,
                color=cor, fill=True, fill_opacity=.9,
                tooltip=escapar(str(r.titulo)),
            ).add_to(fg)
        fg.add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)
    return m


def _selecionado_do_mapa(estado):
    selecao = (estado or {}).get("selection", {})
    objetos = selecao.get("objects", {}) if isinstance(selecao, dict) else {}
    for layer_id in ("concentracoes_pydeck", "os_pydeck", "pocos_pydeck", "loggers_pydeck"):
        encontrados = objetos.get(layer_id, [])
        if encontrados:
            return layer_id, encontrados[0]
    return "", None


def _regiao_cidades(concentracoes, pontos_cluster, mapa_regionais):
    if concentracoes.empty:
        return concentracoes.assign(Regional=pd.Series(dtype=str))
    resultado = concentracoes.copy()
    agrupar = dict(iter(pontos_cluster.groupby("_grupo", sort=False))) if not pontos_cluster.empty else {}
    resultado["Regional"] = [
        regional_da_concentracao_api(agrupar.get(c["GRUPO"]), mapa_regionais)
        if str(c["ID_CONCENTRACAO"]).startswith("API ") else ""
        for _, c in resultado.iterrows()
    ]
    return resultado


def _exibir_fichas_somente_leitura(concentracoes, pontos_cluster, selecionada):
    st.caption(
        "Consulta somente leitura. Nenhum vínculo, status ou histórico será "
        "criado, corrigido ou transferido pelo protótipo."
    )
    if not selecionada:
        st.info("Selecione uma concentração para consultar sua ficha existente.")
        return
    atual = concentracoes.loc[concentracoes["ID_CONCENTRACAO"] == selecionada]
    if atual.empty:
        return
    grupo = pontos_cluster.loc[pontos_cluster["_grupo"] == atual.iloc[0]["GRUPO"]]
    municipios = sorted({str(m).strip() for m in grupo["Cidade"] if str(m).strip()})
    if not municipios:
        return
    chave = chave_concentracao(
        municipios[0], float(atual.iloc[0]["LATITUDE"]), float(atual.iloc[0]["LONGITUDE"]),
        [str(x).strip() for x in grupo["Nº da O.S"]],
    )
    vinculos = listar_vinculos()
    registro = next((v for v in vinculos if str(v.get("chave")) == chave), None)
    if not registro:
        st.info("Nenhuma ficha com vínculo exato para o conjunto atual de O.S.")
        return
    ficha = dados_acompanhamento().get(str(registro.get("evento_id", "")))
    if not ficha:
        st.warning("Vínculo encontrado, mas ficha não disponível na fonte.")
        return
    st.write("**Ficha nº:**", ficha.get("id", "—"))
    st.write("**Status:**", ficha.get("status", "—"))
    st.write("**Regional cadastrada:**", ficha.get("regional", "—"))
    st.write("**Descrição:**", ficha.get("descricao", "—"))
    st.write("**Retorno da operação:**", ficha.get("retorno_operacao", "—"))


def renderizar():
    st.header("🧪 Farol Operacional — laboratório PyDeck")
    st.caption(
        "Espelho experimental de consulta do Módulo 3 · Mesma fonte PONTOS e "
        "EVENTOS · Mapas em PyDeck/WebGL versus Folium/Leaflet."
    )
    st.info(
        "Ambiente somente leitura: dados reais são consultados no Farol, "
        "mas este protótipo NÃO importa O.S., NÃO salva fichas e NÃO realiza limpezas."
    )
    # Exigir ambas as permissões ANTES de solicitar quaisquer fontes reais.
    _exigir_permissao_m3()
    col_atualizar, col_ligacao = st.columns([1, 4])
    if col_atualizar.button("🔄 Atualizar dados", key=CHAVE_PREF + "refresh"):
        ler_pontos_espelho.clear()
        ler_correcoes_espelho.clear()
        ler_regionais_espelho.clear()
        st.rerun()
    col_ligacao.caption("Dados compartilhados em leitura, com cache de 90 segundos.")

    inicio_total = perf_counter()
    try:
        with st.spinner("Lendo PONTOS do Farol em modo somente leitura..."):
            pontos_todos = carregar_pontos_corrigidos()
    except Exception as exc:
        st.error(f"Não foi possível consultar os dados do Farol: {exc}")
        return
    tempo_leitura = perf_counter() - inicio_total

    if pontos_todos.empty:
        st.warning("A fonte PONTOS do Farol está vazia no momento.")
        return

    dias_disponiveis = pontos_todos["_data"].dropna().map(lambda d: d.date())
    dia_final = dias_disponiveis.max() if not dias_disponiveis.empty else datetime.now(FUSO).date()
    dia_inicial = dias_disponiveis.min() if not dias_disponiveis.empty else dia_final

    with st.sidebar:
        st.markdown("### 🧪 Farol PyDeck — Teste")
        modo = st.radio(
            "Tecnologia do mapa",
            ["PyDeck (WebGL)", "Folium (referência)", "Comparação lado a lado"],
            key=CHAVE_PREF + "modo",
        )
        unidade = st.selectbox(
            "Unidade operacional", ["Todas", "THE", "API", "TIM"],
            key=CHAVE_PREF + "unidade",
        )
        filtrar_datas = st.checkbox("Filtrar por datas", value=False, key=CHAVE_PREF + "filtrar_data")
        intervalo = None
        if filtrar_datas:
            intervalo = st.date_input(
                "Data das O.S.", value=(dia_inicial, dia_final),
                min_value=dia_inicial, max_value=dia_final,
                format="DD/MM/YYYY", key=CHAVE_PREF + "datas",
            )
        st.markdown("#### Camadas")
        camadas = [
            camada for camada in CAMADAS
            if st.checkbox(camada, value=camada in ("O.S.", "Concentrações"),
                           key=CHAVE_PREF + camada)
        ]
        limite = st.slider(
            "Máximo de marcadores de O.S.",
            min_value=500, max_value=15000, value=3500, step=500,
            help="Use o mesmo limite no PyDeck e no Folium para uma comparação justa.",
            key=CHAVE_PREF + "limite_os",
        )
        st.caption(f"A referência Folium permanece limitada a {LIMITE_FOLIUM:,} O.S. por segurança.")
        opcao_fichas = st.checkbox(
            "Consultar ficha vinculada (somente leitura)", value=False,
            key=CHAVE_PREF + "fichas",
        )
        opcao_eventos = st.checkbox(
            "Consultar eventos registrados (somente leitura)", value=False,
            key=CHAVE_PREF + "eventos",
        )

    if filtrar_datas:
        if not isinstance(intervalo, (tuple, list)) or len(intervalo) != 2:
            st.warning("Selecione as duas datas do período.")
            return
        pontos_todos = filtrar_periodo(pontos_todos, intervalo[0], intervalo[1])
    if pontos_todos.empty:
        st.warning("Nenhuma O.S. disponível neste período.")
        return

    inicio_calculo = perf_counter()
    # Os IDs e agrupamentos são calculados na base inteira, antes da seleção
    # de unidades, para preservar a numeração independente usada no M3.
    concentracoes, agrupadas = criar_concentracoes(
        pontos_todos, raio_m=RAIO_M3, minimo_os=MIN_OS_M3,
    )
    tempo_calculo = perf_counter() - inicio_calculo

    if unidade != "Todas":
        pontos_mostra = pontos_todos[pontos_todos["_unidade"] == unidade].copy()
        concentracoes_mostra = concentracoes[
            concentracoes["ID_CONCENTRACAO"].astype(str).str.startswith(unidade + " ")
        ].copy()
    else:
        pontos_mostra, concentracoes_mostra = pontos_todos, concentracoes

    if unidade in ("API", "Todas") and not concentracoes_mostra.empty:
        try:
            mapa_regionais = ler_regionais_espelho()
        except Exception:
            mapa_regionais = {}
            st.warning("Cadastro de regionais indisponível; grupos API continuam visíveis.")
        concentracoes_mostra = _regiao_cidades(concentracoes_mostra, agrupadas, mapa_regionais)

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("O.S. selecionadas", len(pontos_mostra))
    col2.metric("O.S. com coordenadas", len(pontos_mostra.dropna(
        subset=["Latitude", "Longitude"
    ])))
    col3.metric("Concentrações", len(concentracoes_mostra))
    col4.metric("O.S. sem coordenadas", len(pontos_mostra) -
                len(pontos_mostra.dropna(subset=["Latitude", "Longitude"])))

    if pontos_mostra.empty:
        st.warning("Nenhuma O.S. encontrada na unidade selecionada.")
        return

    lista_conc = ["Panorama"] + concentracoes_mostra["ID_CONCENTRACAO"].astype(str).tolist()
    escolhido = st.selectbox(
        "Abrir concentração no mapa (teste)",
        lista_conc, key=CHAVE_PREF + "concentracao",
    )
    foco = None
    if escolhido != "Panorama":
        ref = concentracoes_mostra.loc[concentracoes_mostra["ID_CONCENTRACAO"] == escolhido]
        if not ref.empty:
            foco = (float(ref.iloc[0]["LATITUDE"]), float(ref.iloc[0]["LONGITUDE"]))

    todas_os_geo = _os_para_mapa(pontos_mostra)
    os_mapa = todas_os_geo.head(limite)
    if len(todas_os_geo) > limite:
        st.warning(
            f"Exibindo {len(os_mapa):,} de {len(todas_os_geo):,} O.S. no mapa para limitar "
            "o tráfego até o navegador. A análise de concentrações considera TODAS as O.S."
        )
    pocos = pd.DataFrame()
    loggers = pd.DataFrame()
    try:
        if "Poços" in camadas:
            pocos = _ativo_para_mapa(ler_ativos_espelho("pocos"), "POCO")
        if "Loggers" in camadas:
            loggers = _ativo_para_mapa(ler_ativos_espelho("loggers"), "LOGGER")
    except (FileNotFoundError, ValueError, KeyError) as exc:
        st.warning(f"Cadastro de ativos indisponível: {exc}")

    if modo == "Comparação lado a lado":
        col_mapa, col_ranking = st.container(), st.container()
    else:
        col_mapa, col_ranking = st.columns([4.1, 1.7], gap="medium")
    camada_clicada, item_clicado = "", None
    tempo_pydeck, tempo_folium = None, None
    with col_mapa:
        if modo == "Comparação lado a lado":
            col_deck, col_folium = st.columns(2, gap="small")
        else:
            col_deck, col_folium = st.container(), st.container()
        if modo in ("PyDeck (WebGL)", "Comparação lado a lado"):
            with col_deck:
                inicio = perf_counter()
                deck = montar_pydeck(
                    os_mapa, concentracoes_mostra, pocos, loggers,
                    camadas, RAIO_M3, foco=foco,
                )
                tempo_pydeck = perf_counter() - inicio
                st.caption("PyDeck — WebGL/GPU · Clique nos pontos para selecionar")
                selecao = st.pydeck_chart(
                    deck, height=600 if modo != "Comparação lado a lado" else 480,
                    key=CHAVE_PREF + "grafico", on_select="rerun",
                    selection_mode="single-object",
                )
                camada_clicada, item_clicado = _selecionado_do_mapa(selecao)
        if modo in ("Folium (referência)", "Comparação lado a lado"):
            with col_folium:
                dados_folium = os_mapa.head(LIMITE_FOLIUM)
                if len(os_mapa) > LIMITE_FOLIUM:
                    st.warning("Folium usa amostra de 3.500 O.S.; para comparar tempos "
                               "com a mesma amostra ajuste o limite do PyDeck para 3.500.")
                inicio = perf_counter()
                mapa_folium = montar_folium(
                    dados_folium, concentracoes_mostra, pocos, loggers,
                    camadas, RAIO_M3, foco=foco,
                )
                tempo_folium = perf_counter() - inicio
                st.caption("Folium — Leaflet/HTML · Referência visual")
                st_folium(
                    mapa_folium, height=600 if modo != "Comparação lado a lado" else 480,
                    returned_objects=[], key=CHAVE_PREF + "folium",
                )
        st.caption(
            "Medições abaixo: apenas montagem Python; não medem FPS nem "
            "latência de rede. Para comparar a fluidez, movimente e amplie cada mapa."
        )
        st.write(
            f"Consulta da base: **{tempo_leitura:.2f} s** · "
            f"Agrupamento: **{tempo_calculo:.2f} s** · "
            f"PyDeck: **{tempo_pydeck:.3f} s**" if tempo_pydeck is not None
            else f"Consulta: **{tempo_leitura:.2f} s** · Agrupamento: **{tempo_calculo:.2f} s**"
        )
        if tempo_folium is not None:
            st.write(f"Montagem Folium: **{tempo_folium:.3f} s**")

    with col_ranking:
        st.markdown("#### Acionamentos por município")
        ranking = (
            pontos_mostra.groupby("Cidade", dropna=False).size()
            .sort_values(ascending=False)
        )
        st.dataframe(
            ranking.rename("O.S.").head(30),
            use_container_width=True, height=370,
        )
        st.markdown("#### Por bairro")
        municipio_ranking = st.selectbox(
            "Município", ["Todos"] + ranking.index.astype(str).tolist(),
            key=CHAVE_PREF + "municipio",
        )
        base_bairro = (
            pontos_mostra if municipio_ranking == "Todos"
            else pontos_mostra[pontos_mostra["Cidade"] == municipio_ranking]
        )
        st.dataframe(
            base_bairro.groupby("Bairro", dropna=False).size()
            .sort_values(ascending=False).rename("O.S.").head(25),
            use_container_width=True, height=270,
        )

    if item_clicado:
        st.markdown("#### Seleção no mapa PyDeck")
        st.info(
            f"**{item_clicado.get('titulo', 'Elemento')}** — "
            f"{item_clicado.get('subtitulo', '')}"
        )
        if camada_clicada == "concentracoes_pydeck":
            escolhido = str(item_clicado.get("ID_CONCENTRACAO") or escolhido)
        elif camada_clicada == "os_pydeck":
            st.write("**O.S.:**", item_clicado.get("Nº da O.S", "—"))
            st.write("**Bairro:**", item_clicado.get("Bairro", "—"))
            st.write("**Status:**", item_clicado.get("Status OS", "—"))

    if escolhido != "Panorama":
        ref = concentracoes_mostra.loc[concentracoes_mostra["ID_CONCENTRACAO"] == escolhido]
        if not ref.empty:
            c = ref.iloc[0]
            st.subheader(f"📍 {escolhido} — detalhamento somente leitura")
            st.write(
                f"**Municípios:** {', '.join(sorted(set(agrupadas.loc[agrupadas['_grupo'] == c['GRUPO'], 'Cidade'])))} · "
                f"**Bairros:** {c['BAIRROS']} · "
                f"**O.S.:** {int(c['QTD_OS'])} · "
                f"**Matrículas:** {int(c['QTD_MATRICULAS'])}"
            )
            if c.get("Regional"):
                st.caption(f"Regional API: {c['Regional']}")
            grupo = agrupadas[agrupadas["_grupo"] == c["GRUPO"]]
            st.dataframe(
                grupo.reindex(columns=[
                    "Nº da O.S", "Matrícula", "Cidade", "Bairro", "Status OS",
                    "Serviço Executado", "Dt. Emissão",
                ]), hide_index=True, use_container_width=True,
            )
            with st.expander("O.S. próximas ao centro — raio operacional de 750 m"):
                proximas = ordenar_os_proximas(
                    pontos_mostra, float(c["LATITUDE"]), float(c["LONGITUDE"]), 750,
                )
                st.dataframe(
                    proximas.reindex(columns=[
                        "Nº da O.S", "Cidade", "Bairro", "distancia_m",
                    ]).head(200), hide_index=True, use_container_width=True,
                )

    if opcao_fichas:
        with st.expander("📋 Ficha de acompanhamento de produção — somente leitura", expanded=True):
            try:
                _exibir_fichas_somente_leitura(concentracoes_mostra, agrupadas, escolhido)
            except Exception as exc:
                st.warning(f"Não foi possível consultar o acompanhamento: {exc}")

    if opcao_eventos:
        with st.expander("⚡ Eventos da fonte do Farol — somente leitura", expanded=True):
            st.caption(
                "Lista por município, não equivale à vinculação territorial ou temporal "
                "de eventos às O.S. efetuada pelo Módulo 3."
            )
            try:
                eventos = ler_eventos_m3()
                municipios_visiveis = {
                    normalizar_texto(v) for v in pontos_mostra["Cidade"]
                }
                if not eventos.empty and "Cidade" in eventos:
                    eventos = eventos[
                        eventos["Cidade"].map(normalizar_texto).isin(municipios_visiveis)
                    ]
                st.dataframe(
                    eventos.reindex(columns=[
                        "Data", "Cidade", "Status", "Serviço",
                        "Código do Ativo", "Áreas Impactadas", "Protocolo",
                    ]).head(150), hide_index=True, use_container_width=True,
                )
            except Exception as exc:
                st.warning(f"Eventos não disponíveis: {exc}")

    st.caption(
        "Protótipo experimental: reproduz consultas, distribuição espacial, camadas, "
        "concentrações e inspeção. As funções administrativas, edição das fichas, "
        "eventos georreferenciados por polígono e PDFs do M3 permanecem no módulo original."
    )
