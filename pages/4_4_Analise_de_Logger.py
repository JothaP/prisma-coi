"""Módulo 4.4 — Análise de Logger: Monitor de Variação e Análise de Comportamento.

Arquivos enviados são processados somente durante a sessão; nenhuma gravação
é feita no Supabase ou na planilha de origem dos loggers.
"""
from pathlib import Path
import sys
import urllib.parse

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(
    page_title="Análise de Logger — Ferramentas Operacionais",
    page_icon="📡", layout="wide", initial_sidebar_state="expanded",
)

RAIZ = str(Path(__file__).resolve().parent.parent)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from auth import exigir_acesso_modulo, verificar_autenticacao
from logger_monitor_core import (
    ErroBaseLogger, ler_arquivo, preparar_medicoes, mesclar_historico,
    resumir_historico, historico_logger,
)
from logger_comportamento_core import (
    diagnosticar, extrair_historico, ids_disponiveis,
)
from logger_lote_core import catalogar_historicos, analisar_selecionado
from logger_faixa_operacional_core import analisar_faixa_operacional

exigir_acesso_modulo("4")
if not verificar_autenticacao():
    st.warning("Sessão não iniciada ou expirada.")
    if st.button("Ir para o login"):
        st.switch_page("app.py")
    st.stop()


def fnumero(valor, unidade="mca", com_sinal=False):
    if pd.isna(valor):
        return "—"
    numero = f"{float(valor):+.2f}" if com_sinal else f"{float(valor):.2f}"
    return numero.replace(".", ",") + " " + unidade


def _arquivos(uploaded):
    return tuple((f.name, f.getvalue()) for f in uploaded)


@st.cache_data(ttl=300, max_entries=6, show_spinner=False)
def _ler_upload(nome, conteudo):
    return ler_arquivo(nome, conteudo)


def _opcao(filtro, valores, chave):
    opcoes = ["Todos"] + sorted(
        {str(v) for v in valores if pd.notna(v) and str(v).strip() not in ("", "-", "nan")}
    )
    return st.selectbox(filtro, opcoes, key=chave)


def _mapa_url(registro):
    lat = registro.get("Latitude")
    lon = registro.get("Longitude")
    try:
        if pd.notna(lat) and pd.notna(lon) and -90 <= float(lat) <= 90 and -180 <= float(lon) <= 180:
            return f"https://www.google.com/maps?q={float(lat):.7f},{float(lon):.7f}"
    except (TypeError, ValueError):
        pass
    partes = [
        str(registro.get(campo) or "").strip()
        for campo in ("Endereco", "Cidade", "Nome")
        if pd.notna(registro.get(campo))
    ]
    busca = ", ".join(x for x in partes if x and x != "-")
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(
        busca or str(registro.get("Galaxia ID", ""))
    )


def _exibir_detalhes_logger(dados, historico):
    st.divider()
    st.markdown("#### Consulta individual por Galaxia ID")
    ids = sorted(dados["Galaxia ID"].astype(str).unique().tolist())
    busca = st.text_input("Localizar Galaxia ID", key="logger_m4_busca_id").strip()
    if busca:
        correspondentes = [x for x in ids if busca.casefold() in x.casefold()]
    else:
        correspondentes = ids
    if not correspondentes:
        st.warning("Nenhum Galaxia ID corresponde à pesquisa.")
        return
    selecionado = st.selectbox(
        "Selecione um logger", correspondentes, key="logger_m4_id_selecionado",
    )
    row = dados.loc[dados["Galaxia ID"] == selecionado].iloc[0]
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Leitura anterior", fnumero(row["Pressao_Anterior"]))
    col2.metric("Leitura posterior", fnumero(row["Pressao_Atual"]))
    col3.metric("Variação", fnumero(row["Delta_MCA"], com_sinal=True))
    col4.metric("Comparação", row["Tendencia"])

    if row["Tendencia"] == "Não comparável":
        st.warning("Comparação indisponível: " + str(row["Motivo"]))
    st.caption(
        f"Local: {row.get('Cidade') or '—'} · Regional: {row.get('Regional') or '—'} · "
        f"Base: {row.get('Base') or '—'} · Tipo de ponto estimado: "
        f"{row.get('Tipo_Ponto') or '—'}"
    )
    st.write({
        "Nome": row.get("Nome", "—"),
        "Endereço": row.get("Endereco", "—"),
        "Status": row.get("Status", "—"),
        "Estado da instalação": row.get("Estado", "—"),
        "Arquivo anterior": row.get("Arquivo_Origem_Anterior", "—"),
        "Arquivo posterior": row.get("Arquivo_Origem_Atual", "—"),
        "Data anterior": (
            str(row["MedicaoEm_Anterior"]) if pd.notna(row["MedicaoEm_Anterior"]) else "—"
        ),
        "Data posterior": (
            str(row["MedicaoEm_Atual"]) if pd.notna(row["MedicaoEm_Atual"]) else "—"
        ),
    })
    # Contexto da consulta original: comparar a pressão do logger à média
    # da última leitura dos OUTROS loggers do mesmo município.
    if pd.notna(row.get("Cidade")) and pd.notna(row.get("Pressao_Atual")):
        referencia_cidade = dados.loc[
            (dados["Cidade"] == row["Cidade"])
            & (dados["Galaxia ID"] != selecionado)
            & dados["Pressao_Atual"].notna()
        ]
        if not referencia_cidade.empty:
            media_cidade = referencia_cidade["Pressao_Atual"].mean()
            diferenca_cidade = row["Pressao_Atual"] - media_cidade
            st.info(
                f"Comparativo municipal: pressão do logger "
                f"{fnumero(diferenca_cidade, com_sinal=True)} em relação "
                f"à média de {len(referencia_cidade)} outro(s) logger(s) "
                f"de {row['Cidade']} ({fnumero(media_cidade)}). "
                "Comparação de últimas leituras disponíveis, "
                "que podem ter horários diferentes."
            )
    st.link_button("🗺️ Abrir localização no Google Maps", _mapa_url(row))
    st.markdown("#### Evolução das medições carregadas")
    serie = historico_logger(historico, selecionado)
    if serie.empty:
        st.warning("Este logger não possui medições com pressão e data válidas.")
        return
    st.caption(
        f"{len(serie)} leitura(s) distinta(s) com data e pressão válidas. "
        "A curva inclui todos os horários carregados nesta sessão; "
        "as duas últimas leituras são usadas na classificação da variação."
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Mínima", fnumero(serie["Pressao"].min()))
    m2.metric("Máxima", fnumero(serie["Pressao"].max()))
    m3.metric("Média", fnumero(serie["Pressao"].mean()))
    m4.metric(
        "Variação 1ª → última",
        fnumero(serie["Pressao"].iloc[-1] - serie["Pressao"].iloc[0], com_sinal=True)
        if len(serie) > 1 else "—"
    )
    grafico = px.line(
        serie,
        x="MedicaoEm", y="Pressao", markers=True,
        title=f"Variação de pressão — Logger {selecionado}",
        labels={"MedicaoEm": "Data/hora da medição", "Pressao": "Pressão (mca)"},
        hover_data={"Arquivo_Origem": True, "MedicaoEm": "|%d/%m/%Y %H:%M"},
    )
    grafico.add_hline(
        y=float(serie["Pressao"].mean()), line_dash="dash",
        annotation_text="Média das medições", annotation_position="top right",
    )
    if len(serie) <= 20:
        grafico.update_traces(
            text=[f"{v:.1f}".replace(".", ",") for v in serie["Pressao"]],
            textposition="top center", mode="lines+markers+text",
        )
    grafico.update_layout(hovermode="x unified", height=430)
    st.plotly_chart(grafico, use_container_width=True)
    with st.expander("Ver todos os horários carregados"):
        st.dataframe(
            serie[["MedicaoEm", "Pressao", "Arquivo_Origem"]].rename(
                columns={"MedicaoEm": "Horário real", "Pressao": "Pressão (mca)",
                         "Arquivo_Origem": "Arquivo de origem"}
            ), hide_index=True, use_container_width=True,
        )
    st.caption(
        "O gráfico representa as leituras presentes nas bases carregadas, "
        "não uma série contínua de todas as medições do equipamento. "
        "Para comparar com o padrão histórico diário, utilize Análise de Comportamento."
    )


def _monitor():
    st.markdown("### 📈 Monitor de Variação")
    st.caption(
        "Carregue bases coletadas em diferentes horários ao longo do dia. "
        "O monitor acumula as leituras nesta sessão, identifica a variação "
        "entre os dois últimos horários reais de cada logger e permite "
        "consultar o gráfico com todos os pontos importados."
    )

    if "m4_logger_monitor_historico" not in st.session_state:
        st.session_state["m4_logger_monitor_historico"] = pd.DataFrame()
    if "m4_logger_monitor_total_arquivos" not in st.session_state:
        st.session_state["m4_logger_monitor_total_arquivos"] = 0
    if "m4_logger_monitor_upload_versao" not in st.session_state:
        st.session_state["m4_logger_monitor_upload_versao"] = 0

    arquivos = st.file_uploader(
        "Importar bases de loggers (vários arquivos em um único campo)",
        type=["xlsx", "xls", "csv"],
        accept_multiple_files=True,
        key=f"m4_logger_monitor_upload_{st.session_state['m4_logger_monitor_upload_versao']}",
        help=(
            "Selecione várias exportações de horários diferentes ou acrescente "
            "novas bases conforme o dia avança, clicando em Adicionar bases."
        ),
    )
    col_add, col_clear = st.columns([3, 1])
    with col_add:
        adicionar = st.button(
            "➕ Adicionar bases ao monitoramento",
            type="primary", use_container_width=True,
            disabled=not bool(arquivos), key="m4_logger_adicionar_bases",
        )
    with col_clear:
        limpar = st.button(
            "🗑️ Limpar monitoramento",
            use_container_width=True,
            key="m4_logger_limpar_bases",
        )
    if limpar:
        st.session_state["m4_logger_monitor_historico"] = pd.DataFrame()
        st.session_state["m4_logger_monitor_total_arquivos"] = 0
        st.session_state["m4_logger_monitor_upload_versao"] += 1
        st.rerun()

    if adicionar:
        novas = []
        falhas = []
        with st.spinner("Importando as exportações e verificando horários..."):
            for arquivo in arquivos:
                try:
                    planilha = _ler_upload(arquivo.name, arquivo.getvalue())
                    novas.append(preparar_medicoes(planilha, arquivo.name))
                except (ErroBaseLogger, ValueError, KeyError, ImportError, OSError) as exc:
                    falhas.append(f"{arquivo.name}: {exc}")
            if novas:
                st.session_state["m4_logger_monitor_historico"] = mesclar_historico(
                    st.session_state["m4_logger_monitor_historico"],
                    pd.concat(novas, ignore_index=True),
                )
                st.session_state["m4_logger_monitor_total_arquivos"] += len(novas)
                st.session_state["m4_logger_monitor_upload_versao"] += 1
                st.session_state["m4_logger_monitor_ultima_importacao"] = (
                    f"{len(novas)} arquivo(s) incluído(s)."
                )
            if falhas:
                st.session_state["m4_logger_monitor_falhas"] = falhas
            else:
                st.session_state.pop("m4_logger_monitor_falhas", None)
        if novas:
            st.rerun()

    if st.session_state.get("m4_logger_monitor_ultima_importacao"):
        st.success(st.session_state.pop("m4_logger_monitor_ultima_importacao"))
    for falha in st.session_state.get("m4_logger_monitor_falhas", []):
        st.error(f"Falha na importação: {falha}")

    historico = st.session_state["m4_logger_monitor_historico"]
    if historico.empty:
        st.info(
            "Selecione uma ou várias bases e clique em **Adicionar bases**. "
            "Depois, faça novas importações no mesmo campo ao longo do dia "
            "para atualizar os resultados e os gráficos."
        )
        return

    try:
        comparacao = resumir_historico(historico)
    except (ErroBaseLogger, ValueError, KeyError, OSError) as erro:
        st.error(f"Não foi possível analisar as leituras importadas: {erro}")
        return

    if comparacao.empty:
        st.warning("Nenhum logger com Galaxia ID identificado.")
        return
    comparaveis = comparacao["Delta_MCA"].notna()
    resumo = comparacao["Tendencia"].value_counts()
    colunas = st.columns(6)
    for coluna, titulo, valor in zip(
        colunas,
        ("Loggers distintos", "Comparáveis", "Quedas", "Aumentos", "Estáveis", "Sem comparação"),
        (
            len(comparacao), int(comparaveis.sum()),
            int(resumo.get("Queda (-)", 0)),
            int(resumo.get("Aumento (+)", 0)),
            int(resumo.get("Estável", 0)),
            int(resumo.get("Não comparável", 0)),
        ),
    ):
        coluna.metric(titulo, valor)
    st.caption(
        f"Arquivos adicionados nesta sessão: "
        f"{st.session_state['m4_logger_monitor_total_arquivos']} · "
        f"{len(historico)} registros de logger/horário distintos. "
        "Variação = pressão da última leitura − pressão da penúltima, "
        "sempre usando horários de medição diferentes."

    )
    if not comparaveis.all():
        st.warning(
            f"{(~comparaveis).sum()} logger(s) ainda sem duas leituras "
            "comparáveis em horários diferentes ou com dados incompletos. "
            "Veja o motivo na tabela; ausência de dados não significa estabilidade."
        )

    c_reg, c_cid, c_est, c_inst, c_tipo, c_tend = st.columns([1.3,1.5,1,1.1,1.1,1.3])
    with c_reg:
        reg = _opcao("Regional", comparacao["Regional"], "m4_logger_regional")
    cidades_validas = comparacao if reg == "Todos" else comparacao[comparacao["Regional"] == reg]
    with c_cid:
        cidade = _opcao("Cidade", cidades_validas["Cidade"], "m4_logger_cidade")
    with c_est:
        status = _opcao("Status", comparacao["Status"], "m4_logger_status")
    with c_inst:
        estado = _opcao("Instalação", comparacao["Estado"], "m4_logger_estado")
    with c_tipo:
        tipo = _opcao("Tipo de ponto", comparacao["Tipo_Ponto"], "m4_logger_tipo")
    with c_tend:
        tendencia = _opcao("Tendência", comparacao["Tendencia"], "m4_logger_tendencia")
    filtrados = comparacao.copy()
    for campo, valor in (
        ("Regional", reg), ("Cidade", cidade), ("Status", status),
        ("Estado", estado), ("Tipo_Ponto", tipo), ("Tendencia", tendencia),
    ):
        if valor != "Todos":
            filtrados = filtrados.loc[filtrados[campo] == valor]

    col_top, _ = st.columns([1,4])
    with col_top:
        top = st.selectbox("Mostrar", [10, 20, 50, "Todos"], key="m4_logger_top")
    mostrar = filtrados if top == "Todos" else filtrados.head(int(top))
    st.caption(
        f"{len(filtrados)} logger(s) após os filtros; "
        f"exibindo {len(mostrar)}."
    )
    colunas_tabela = [
        "Galaxia ID", "Cidade", "Regional", "Base", "Tipo_Ponto",
        "Tendencia", "Pressao_Anterior", "Pressao_Atual", "Delta_MCA",
        "MedicaoEm_Anterior", "MedicaoEm_Atual", "Qtd_Medicoes",
        "Status", "Estado", "Motivo",
    ]
    tabela = mostrar[colunas_tabela].copy().rename(columns={
        "Tendencia": "Tendência",
        "Pressao_Anterior": "Pressão anterior (mca)",
        "Pressao_Atual": "Pressão atual (mca)",
        "Delta_MCA": "Variação (mca)",
        "MedicaoEm_Anterior": "Horário anterior",
        "MedicaoEm_Atual": "Horário atual",
        "Tipo_Ponto": "Tipo de ponto",
        "Qtd_Medicoes": "Horários com medição",
    })
    st.dataframe(
        tabela, hide_index=True, use_container_width=True,
        column_config={
            "Pressão anterior (mca)": st.column_config.NumberColumn(format="%.2f"),
            "Pressão atual (mca)": st.column_config.NumberColumn(format="%.2f"),
            "Variação (mca)": st.column_config.NumberColumn(format="%+.2f"),
        },
    )
    st.download_button(
        "⬇️ Exportar resultado filtrado (CSV)",
        data=filtrados.drop(columns=["_merge"], errors="ignore").to_csv(
            index=False, sep=";", decimal=","
        ).encode("utf-8-sig"),
        file_name="monitor_variacao_loggers.csv",
        mime="text/csv", key="m4_logger_download_monitor",
    )
    if comparacao["Delta_MCA"].notna().any():
        maiores = comparacao.dropna(subset=["Delta_MCA"]).head(20)
        fig = px.bar(
            maiores, x="Galaxia ID", y="Delta_MCA",
            color="Tendencia",
            title="20 maiores variações absolutas (mca)",
            labels={"Delta_MCA":"Variação (mca)","Galaxia ID":"Logger"},
        )
        st.plotly_chart(fig, use_container_width=True)
    _exibir_detalhes_logger(comparacao, historico)


@st.cache_data(ttl=600, max_entries=3, show_spinner=False)
def _catalogar_uploads_historicos(arquivos):
    # Somente leitura e agrupamento: o diagnóstico é calculado para o ID
    # selecionado depois, sem processar desnecessariamente todo o catálogo.
    return catalogar_historicos(arquivos)


def _campo_limite_local(sufixo):
    habilitado = st.checkbox(
        "Utilizar limite mínimo operacional específico (opcional)",
        value=False,
        key=f"m4_logger_limite_habilitado_{sufixo}",
        help=(
            "Somente habilite quando houver um limite mínimo aplicável ao(s) "
            "ponto(s) analisado(s). Não existe um limite universal definido "
            "por esta ferramenta. No lote, o mesmo valor será aplicado a todos."
        ),
    )
    if not habilitado:
        return None
    return st.number_input(
        "Limite mínimo informado pelo operador (mca)",
        min_value=0.0,
        max_value=150.0,
        value=10.0,
        step=0.5,
        key=f"m4_logger_limite_valor_{sufixo}",
        help="O valor é apenas ilustrativo até ser informado e confirmado pelo operador.",
    )


def _mostrar_diagnostico(dados, diagnostico, logger_id=None):
    """Exibe somente o diagnóstico do logger escolhido no seletor."""
    st.caption(
        f"Logger: {logger_id or 'identificador não disponível'} · "
        f"Última leitura do arquivo: "
        f"{diagnostico['data_ultima']:%d/%m/%Y %H:%M} · "
        f"{len(dados)} leituras válidas."
    )

    direcao = diagnostico["direcao"]
    prioridade = diagnostico["prioridade"]
    if prioridade == "Alta prioridade":
        st.error(
            "🔴 Prioridade alta para investigação — patamar próximo de zero "
            "persistente. Verificar a integridade do logger e a situação da rede."
        )
    elif direcao == "Abaixo do padrão":
        st.warning(
            "🟠 Pressão abaixo do padrão histórico do horário. "
            "Verificar duração e possíveis impactos no abastecimento."
        )
    elif direcao == "Acima do padrão":
        st.info(
            "🔵 Pressão acima do padrão histórico do horário. "
            "Isso não significa falta de água; avaliar eventuais condições de sobrepressão."
        )
    elif direcao == "Atípico dentro da faixa":
        st.info(
            "🔎 Leitura pouco frequente, embora dentro da faixa histórica "
            "do horário. A classificação isolada não confirma anormalidade."
        )
    elif direcao == "Dentro do padrão":
        st.success("✅ Pressão dentro do padrão estatístico daquele horário.")
        st.caption(
            "Padrão histórico não comprova pressão suficiente para o abastecimento. "
            "A avaliação hidráulica deve considerar as condições do ponto."
        )
    else:
        st.warning(
            "⚪ Referência histórica insuficiente para classificar o horário."
        )

    a, b, c, d = st.columns(4)
    a.metric("Última pressão", fnumero(diagnostico["pressao_ultima"]))
    b.metric(
        "Mediana neste horário",
        fnumero(diagnostico["referencia_horario_mediana"]),
        help="Mediana de leituras de dias anteriores na faixa horária ±30 min.",
    )
    c.metric(
        "Desvio da mediana",
        fnumero(diagnostico["desvio_mca"], com_sinal=True),
        help="Diferença entre a última pressão e a mediana do mesmo horário.",
    )
    d.metric("Prioridade investigativa", prioridade)

    st.markdown("#### Diagnóstico operacional")
    st.write(diagnostico["diagnostico"])
    st.caption(
        f"Referência ±30 min: {diagnostico['medicoes_referencia']} medição(ões) "
        f"em {diagnostico['dias_referencia']} dia(s) anteriores; "
        "classificação requer ao menos 5 dias e 25 medições. "
        "Persistência limitada a intervalos de até 30 minutos entre leituras."
    )
    if diagnostico["referencia_inferior"] is not None:
        st.info(
            "Faixa histórica ampliada pela tolerância, específica do horário da "
            "última medição: "
            f"{fnumero(diagnostico['referencia_inferior'])} a "
            f"{fnumero(diagnostico['referencia_superior'])}. "
            "A classificação considera também a frequência de valores próximos."
        )

    grafico = px.line(
        dados, x="data", y="pressao", markers=False,
        title=f"Histórico de pressão{f' — {logger_id}' if logger_id else ''}",
        labels={"data": "Data/hora", "pressao": "Pressão (mca)"},
    )
    grafico.update_layout(hovermode="x unified", height=430)
    st.plotly_chart(grafico, use_container_width=True)
    st.caption(
        "A faixa histórica de referência é válida para o horário da última "
        "medição, não para toda a curva. Os dados não permitem confirmar "
        "sozinhos a causa de possíveis anormalidades."
    )
    with st.expander("Ver medições utilizadas"):
        st.dataframe(
            dados.rename(
                columns={"data": "Data/hora", "pressao": "Pressão (mca)"}
            ), hide_index=True, use_container_width=True,
        )
    texto = (
        f"Análise de Comportamento — {logger_id or 'logger não identificado'}\n"
        + f"Classificação histórica: {diagnostico['classificacao']}\n"
        + f"Direção: {direcao}\n"
        + f"Prioridade investigativa: {prioridade}\n"
        + diagnostico["diagnostico"] + "\n"
        + f"Referência: {diagnostico['dias_referencia']} dias, "
        + f"{diagnostico['medicoes_referencia']} medições\n"
    )
    st.download_button(
        "⬇️ Exportar diagnóstico individual (TXT)",
        data=texto.encode("utf-8"),
        file_name="analise_comportamento_logger.txt",
        mime="text/plain", key="m4_logger_download_analisador_selecionado",
    )


def _resumo_30min(dados, inicio, limite):
    """Intervalos semiabertos, identificados pela data de início inclusive na virada do dia."""
    from logger_diagnostico_operacional import LIMIAR_ZERO_MCA, DURACAO_MIN

    fim = inicio + pd.Timedelta(minutes=30)
    base = dados.loc[dados.data < fim, ["data", "pressao"]].dropna().sort_values("data")
    base = base.drop_duplicates("data", keep="last").reset_index(drop=True)
    trecho = base.loc[base.data >= inicio].copy()
    if len(trecho) < 2:
        raise ValueError(f"Faixa com {len(trecho)} leitura(s). Selecione 30 minutos com pelo menos duas medições distintas.")
    anteriores = base.loc[base.data < inicio].copy()
    deslocado = anteriores.data - (inicio - inicio.normalize())
    historico = anteriores.loc[deslocado.dt.hour.eq(0) & deslocado.dt.minute.lt(30)]
    diarios = historico.groupby(deslocado.loc[historico.index].dt.date).pressao.agg(["mean", "size"])
    diarios = diarios.loc[diarios["size"] >= 2]
    medias = diarios["mean"]
    total = int(diarios["size"].sum())
    media = float(trecho.pressao.mean())
    minima = float(trecho.pressao.min())
    mediana = desvio = None
    situacao = "Referência insuficiente"
    if len(medias) >= 5 and total >= 25:
        mediana = float(medias.median())
        desvio = media - mediana
        baixo, alto = medias.quantile([.05, .95])
        margem = max(.8, .07 * (alto - baixo))
        if media < baixo - margem:
            situacao = "Abaixo do padrão"
        elif media > alto + margem:
            situacao = "Acima do padrão"
        elif (medias.sub(media).abs() <= margem).mean() < .10:
            situacao = "Atípico dentro da faixa"
        else:
            situacao = "Dentro do padrão"

    perto_zero = trecho.pressao <= LIMIAR_ZERO_MCA
    blocos = trecho.loc[perto_zero].groupby((~perto_zero).cumsum()).data.agg(["min", "max", "size"])
    persistente = ((blocos["size"] >= 3) & ((blocos["max"] - blocos["min"]) >= pd.Timedelta(minutes=DURACAO_MIN))).any()
    from logger_diagnostico_operacional import (
        _ultima_janela, _janela_contigua, _houve_recuperacao, JANELA_RECUPERACAO_H,
    )
    ultima = trecho.iloc[-1]
    final = float(ultima.pressao)
    hora_min = trecho.loc[trecho.pressao.idxmin(), "data"]
    resumo = (
        f"Na faixa de {inicio:%d/%m às %H:%M} até {fim:%H:%M}, a pressão média foi de "
        f"{fnumero(media)}. A mínima foi de {fnumero(minima)} às {hora_min:%H:%M}. "
        f"A última medição da faixa registrou {fnumero(final)} às {ultima.data:%H:%M}."
    )
    inferior = None
    if mediana is not None:
        inferior = float(baixo - margem)
        resumo += (
            f" Em {len(medias)} dias anteriores, a mediana das médias desse intervalo foi de "
            f"{fnumero(mediana)}, com faixa habitual ampliada de {fnumero(inferior)} a "
            f"{fnumero(alto + margem)}. O desvio foi de {fnumero(desvio, com_sinal=True)}. "
            f"Classificação da média: {situacao.lower()}."
        )
    else:
        resumo += f" As {total} medições de {len(medias)} dias anteriores são insuficientes para definir o padrão."

    recente = _ultima_janela(base)
    delta = final - float(recente.pressao.iloc[0])
    amplitude = float(recente.pressao.max() - recente.pressao.min())
    movimento = (f"Nos 90 minutos até a última medição da faixa, entre "
                 f"{recente.data.iloc[0]:%H:%M} e {ultima.data:%H:%M}, ")
    if abs(delta) >= 3:
        movimento += f"houve {'elevação' if delta > 0 else 'queda'} líquida de {fnumero(abs(delta))}."
    elif amplitude >= 3:
        movimento += f"a pressão oscilou {fnumero(amplitude)}, com variação líquida de {fnumero(delta, com_sinal=True)}."
    else:
        movimento += f"a amplitude foi de {fnumero(amplitude)}, sem variação relevante."
    if recente.data.diff().gt(pd.Timedelta(minutes=30)).any():
        movimento += " Há lacunas superiores a 30 minutos. A continuidade é incerta."

    n_zero, tempo_zero = _janela_contigua(base, lambda v: v <= LIMIAR_ZERO_MCA)
    zero_final = n_zero >= 3 and tempo_zero >= DURACAO_MIN
    baixa_final = False
    if inferior is not None:
        n, tempo = _janela_contigua(base, lambda v: v < inferior, inicio_janela=inicio)
        baixa_final = n >= 3 and tempo >= DURACAO_MIN
        if baixa_final:
            movimento += (f" As últimas {n} leituras da faixa permaneceram abaixo de "
                          f"{fnumero(inferior)} por {tempo:.0f} minutos.")
    recuperou, instante = _houve_recuperacao(base, inferior, final)
    zeros = base.loc[(base.data >= ultima.data - pd.Timedelta(hours=JANELA_RECUPERACAO_H))
                     & (base.pressao <= LIMIAR_ZERO_MCA)]
    if zero_final:
        movimento += f" A pressão permaneceu próxima de zero nos últimos {tempo_zero:.0f} minutos observados."
    elif recuperou:
        movimento += (f" Após a leitura próxima de zero em {instante:%d/%m às %H:%M}, "
                      "as duas últimas medições atingiram pelo menos 5 mca. Há sinal de recuperação, "
                      "sem confirmação de normalização do abastecimento.")
    elif not zeros.empty:
        movimento += (f" Houve pressão próxima de zero em {zeros.data.iloc[-1]:%d/%m às %H:%M}. "
                      "Até o fim da faixa, a recuperação permanece inconclusiva.")
    if persistente or zero_final:
        prioridade, motivo = "Alta prioridade", "Houve um episódio persistente de pressão próxima de zero."
    elif media <= LIMIAR_ZERO_MCA or final <= LIMIAR_ZERO_MCA:
        prioridade, motivo = "Atenção", "A média ou a leitura final ficou próxima de zero."
    elif limite is not None and min(media, final) < limite:
        prioridade, motivo = "Atenção", f"A média ou o fechamento ficou abaixo do limite local de {fnumero(limite)}."
    elif situacao == "Abaixo do padrão" or baixa_final:
        prioridade = "Atenção"
        motivo = ("A média ficou abaixo da faixa histórica." if situacao == "Abaixo do padrão"
                  else "A pressão permaneceu reduzida no final do intervalo.")
    elif minima <= LIMIAR_ZERO_MCA or (limite is not None and minima < limite):
        prioridade, motivo = "Monitorar", "A mínima indica uma queda pontual que a média pode ocultar."
    elif mediana is None:
        prioridade, motivo = situacao, "Verifique o histórico disponível para esse horário."
    elif situacao != "Dentro do padrão":
        prioridade, motivo = "Monitorar", "A média difere do comportamento habitual do horário."
    elif delta <= -3 or amplitude >= 3 or recuperou:
        prioridade, motivo = "Monitorar", "A média está dentro do padrão, mas houve variação recente ou recuperação."
    else:
        prioridade = "Sem sinal histórico de queda"
        motivo = "A média segue o padrão histórico. Isso não comprova pressão suficiente no ponto."
    motivo = f"{resumo}\n\n{movimento}\n\nPrioridade investigativa: {prioridade}. {motivo}"
    return trecho, media, minima, mediana, desvio, prioridade, motivo, len(medias), total


def _mostrar_30min(dados, logger, limite):
    import datetime as dt
    dias = sorted(dados.data.dt.date.unique(), reverse=True)
    a, b = st.columns(2)
    dia = a.selectbox("Data da análise", dias, format_func=lambda d: d.strftime("%d/%m/%Y"),
                      key=f"m44_dia_{logger}")
    padrao = (dados.data.max() - pd.Timedelta(minutes=29)).floor("5min")
    hora = b.time_input("Início da faixa", value=padrao.time() if padrao.date() == dias[0] else dt.time(0, 0), step=300, key=f"m44_hora_{logger}")
    if hora is None:
        return
    inicio = pd.Timestamp(dt.datetime.combine(dia, hora), tz=dados.data.dt.tz)
    fim = inicio + pd.Timedelta(minutes=30)
    rotulo = f"{inicio:%d/%m/%Y %H:%M} até {fim:%d/%m/%Y %H:%M}"
    st.caption(f"{rotulo} · A leitura no horário final pertence à próxima faixa.")
    try:
        trecho, media, minima, mediana, desvio, prioridade, motivo, dias_ref, total = _resumo_30min(dados, inicio, limite)
    except ValueError as erro:
        st.warning(str(erro))
        return
    metricas = [
        ("Pressão média", fnumero(media)), ("Pressão mínima", fnumero(minima)),
        ("Mediana histórica", fnumero(mediana)), ("Desvio da mediana", fnumero(desvio, com_sinal=True)),
        ("Prioridade investigativa", prioridade),
    ]
    for coluna, (nome, valor) in zip(st.columns([1, 1, 1, 1, 1.35]), metricas):
        coluna.metric(nome, valor)
    st.markdown("#### Diagnóstico operacional")
    st.write(motivo)
    referencia = (f"{len(trecho)} leituras de {trecho.data.min():%H:%M} a {trecho.data.max():%H:%M}. "
                  f"Referência histórica de {dias_ref} dias anteriores e {total} medições. "
                  "Cada dia contribui com a média da mesma faixa de 30 minutos.")
    st.caption(referencia)
    avisos = []
    if mediana is None:
        avisos.append("A comparação exige 5 dias e 25 medições históricas, com ao menos duas por dia na faixa.")
    lacunas = pd.Series([inicio, *trecho.data, fim]).diff()
    if lacunas.max() > pd.Timedelta(minutes=10) or fim > dados.data.max() + dados.data.sort_values().diff().median():
        avisos.append("Cobertura parcial ou espaçada. Confira os horários antes de interpretar a média.")
    for aviso in avisos:
        st.warning(aviso)
    entorno = dados.loc[dados.data.between(inicio - pd.Timedelta(hours=1), fim + pd.Timedelta(hours=1))]
    fig = px.line(entorno, x="data", y="pressao", markers=True, title=f"Pressão — {logger}",
                  labels={"data": "Data/hora", "pressao": "Pressão (mca)"})
    fig.add_vrect(x0=inicio.to_pydatetime(), x1=fim.to_pydatetime(), fillcolor="#16b8ac", opacity=.22, line_width=0)
    fig.update_layout(hovermode="x unified", height=420)
    st.plotly_chart(fig, use_container_width=True)
    st.caption("A área destacada indica as leituras analisadas. Os pontos externos dão contexto à curva.")
    with st.expander("Ver medições da faixa"):
        st.dataframe(trecho.rename(columns={"data":"Data/hora", "pressao":"Pressão (mca)"}),
                     hide_index=True, use_container_width=True)
    texto = "\n".join([f"Análise de comportamento — {logger}", rotulo + " (fim exclusivo)",
                      *[f"{nome}: {valor}" for nome, valor in metricas], motivo, referencia, *avisos])
    st.download_button("⬇️ Exportar diagnóstico individual (TXT)", data=texto.encode("utf-8"),
                       file_name=f"analise_faixa_{inicio:%Y%m%d_%H%M}.txt", mime="text/plain", key="m44_txt_faixa")


def _comportamento():
    st.markdown("### 📉 Análise de Comportamento")
    st.caption(
        "Importe vários históricos de uma única vez e utilize o seletor "
        "para consultar o diagnóstico de cada logger. A ferramenta analisa "
        "somente o equipamento selecionado, sem misturar suas medições com "
        "as dos demais."
    )
    arquivos = st.file_uploader(
        "Importar históricos de loggers (XLSX, XLS ou CSV)",
        type=["xlsx", "xls", "csv"],
        accept_multiple_files=True,
        key="m4_logger_historicos_seletor",
        help=(
            "Permite enviar vários arquivos ou um arquivo com diversos "
            "Galaxia ID. Depois, selecione o equipamento desejado."
        ),
    )
    if not arquivos:
        st.info(
            "Selecione um ou mais arquivos de históricos para "
            "habilitar o seletor de loggers."
        )
        return

    try:
        with st.spinner("Organizando históricos por Galaxia ID..."):
            catalogo, origens, falhas = _catalogar_uploads_historicos(
                _arquivos(arquivos)
            )
    except (ErroBaseLogger, ValueError, KeyError, OSError) as erro:
        st.error(f"Não foi possível importar os históricos: {erro}")
        return

    st.caption(
        f"{len(arquivos)} arquivo(s) enviado(s) · "
        f"{len(catalogo)} histórico(s) identificado(s). "
        "Os dados permanecem disponíveis enquanto os arquivos estiverem "
        "selecionados nesta sessão."
    )
    if falhas:
        st.warning(
            f"{len(falhas)} arquivo(s) não puderam ser interpretados. "
            "Os demais históricos permanecem disponíveis."
        )
        with st.expander("Ver erros de importação"):
            for falha in falhas:
                st.write(falha)

    ids = list(catalogo)
    escolhido = st.selectbox(
        "Selecione o logger para analisar (Galaxia ID)",
        ids,
        key="m4_logger_seletor_comportamento",
        help=(
            "O diagnóstico e o gráfico abaixo se referem somente ao ID "
            "escolhido. Digite parte do identificador para localizá-lo."
        ),
    )
    if escolhido is None:
        return
    if escolhido.startswith("Arquivo: "):
        st.info(
            "Este histórico não contém um Galaxia ID identificado. "
            "O nome do arquivo é usado apenas como referência de seleção; "
            "confirme a origem do equipamento."
        )
    fontes = origens.get(escolhido, [])
    st.caption(
        f"Histórico selecionado: **{escolhido}** · "
        f"arquivo(s) correspondente(s): {', '.join(fontes)}"
    )
    limite = _campo_limite_local("seletor")

    try:
        dados, nome_coluna, diagnostico = analisar_selecionado(
            catalogo, escolhido, limiar_min_mca=limite
        )
    except (ErroBaseLogger, ValueError, KeyError, TypeError, IndexError) as erro:
        st.error(f"Não foi possível analisar o logger {escolhido}: {erro}")
        return

    st.caption(
        f"Coluna de pressão utilizada: {nome_coluna}. "
        "Confirme que os valores originais estão em mca. "
        "A ferramenta não converte automaticamente valores de bar."
    )
    modo = st.radio("Período de análise", ["Última leitura", "Faixa de 30 minutos"],
                    horizontal=True, key="m44_periodo_comportamento")
    if modo == "Faixa de 30 minutos":
        _mostrar_30min(dados, escolhido, limite)
    else:
        _mostrar_diagnostico(dados, diagnostico, escolhido)




def _faixa_operacional():
    st.markdown("### 📏 Análise de Faixa Operacional")
    st.caption(
        "Apresenta a faixa estatística do logger, a média das trajetórias que "
        "terminaram em perda total (0,00 mca) e a progressão para zero por "
        "patamar. A ferramenta apoia a análise; não configura alarmes."
    )
    arquivos = st.file_uploader(
        "Importar históricos de loggers (XLSX, XLS ou CSV)",
        type=["xlsx", "xls", "csv"],
        accept_multiple_files=True,
        key="m4_logger_historicos_faixa_operacional",
        help="Envie históricos de um ou vários equipamentos. Cada Galaxia ID é analisado isoladamente.",
    )
    if not arquivos:
        st.info("Selecione um ou mais históricos para iniciar a análise da faixa operacional.")
        return
    try:
        with st.spinner("Organizando históricos por Galaxia ID..."):
            catalogo, origens, falhas = _catalogar_uploads_historicos(_arquivos(arquivos))
    except (ErroBaseLogger, ValueError, KeyError, OSError) as erro:
        st.error(f"Não foi possível importar os históricos: {erro}")
        return
    if falhas:
        st.warning(f"{len(falhas)} arquivo(s) não puderam ser interpretados.")
        with st.expander("Ver erros de importação"):
            for falha in falhas:
                st.write(falha)
    escolhido = st.selectbox(
        "Selecione o logger (Galaxia ID)",
        list(catalogo),
        key="m4_logger_seletor_faixa_operacional",
    )
    if escolhido is None:
        return
    id_real = None if escolhido.startswith("Arquivo: ") else escolhido
    try:
        dados, coluna, _ = extrair_historico(catalogo[escolhido], id_real)
        resultado = analisar_faixa_operacional(dados)
    except (ErroBaseLogger, ValueError, KeyError, TypeError, IndexError) as erro:
        st.error(f"Não foi possível analisar a faixa operacional: {erro}")
        return

    st.caption(
        f"Logger: **{escolhido}** · {len(origens.get(escolhido, []))} arquivo(s) · "
        f"Coluna de pressão: {coluna}. Confirme que os valores estão em mca."
    )
    if resultado["status"] == "Dados insuficientes":
        st.warning(
            f"Histórico insuficiente: {resultado['quantidade']} medições em "
            f"{resultado['dias']} dias. São necessárias pelo menos 25 medições "
            "distribuídas em 5 dias para estimar a faixa."
        )
        return

    a, b, c, d = st.columns(4)
    a.metric("Pressão mínima padrão (P05)", fnumero(resultado["minimo"]))
    b.metric("Pressão média padrão", fnumero(resultado["media"]))
    c.metric("Pressão máxima padrão (P95)", fnumero(resultado["maximo"]))
    tempo_medio = resultado["tempo_medio_recuperacao_min"]
    d.metric(
        "Tempo médio de recuperação até a média",
        f"{tempo_medio:.0f} min".replace(".", ",")
        if tempo_medio is not None else "Amostra insuficiente",
        help=(
            "Intervalo entre a primeira medição abaixo do P05 e a primeira "
            "medição que alcança ou supera a média do histórico. Exige pelo "
            "menos três episódios recuperados e elegíveis."
        ),
    )

    e, f, g, h = st.columns(4)
    e.metric("Episódios abaixo do mínimo padrão", resultado["episodios_detectados"])
    f.metric(
        "Medições abaixo do mínimo padrão",
        resultado["medicoes_abaixo_minimo"],
        help=f"{resultado['percentual_medicoes_abaixo_minimo']:.1f}% das medições válidas do histórico.",
    )
    g.metric("Menor pressão observada", fnumero(resultado["menor_pressao_observada"]))
    referencia = resultado["pressao_referencia_critica_mca"]
    if resultado["minimo"] <= 0.0:
        valor_referencia = "Não aplicável"
        ajuda_referencia = (
            "O P05 deste logger é 0,00 mca. Como não há faixa abaixo do mínimo "
            "padrão, a pressão de referência crítica não é calculada."
        )
    elif referencia is None:
        valor_referencia = "Sem trajetória válida"
        ajuda_referencia = (
            "Não há episódio com uma trajetória observada que tenha começado "
            "abaixo do P05 e atingido exatamente 0,00 mca."
        )
    else:
        valor_referencia = fnumero(referencia)
        ajuda_referencia = (
            "Média das médias individuais das trajetórias que começaram abaixo "
            "do P05 e terminaram na primeira leitura exatamente igual a 0,00 mca. "
            "A leitura zero está incluída; cada episódio tem o mesmo peso."
        )
    h.metric(
        "Pressão de Referência Crítica",
        valor_referencia,
        help=ajuda_referencia,
    )

    st.caption(
        f"Faixa estatística P05–P95: {fnumero(resultado['minimo'])} a "
        f"{fnumero(resultado['maximo'])} · Base: {resultado['quantidade']} "
        f"medições em {resultado['dias']} dias."
    )

    if resultado["minimo"] <= 0.0:
        st.info(
            "P05 igual a 0,00 mca: não é apontada pressão de referência crítica "
            "para este logger."
        )
    elif referencia is not None:
        st.info(
            f"Referência calculada pela média de "
            f"{resultado['episodios_perda_total_com_trajetoria']} trajetórias "
            f"que terminaram exatamente em 0,00 mca. Episódios recuperados cuja "
            f"menor pressão seja igual ou inferior a {fnumero(referencia)} mca "
            "não entram no cálculo do tempo de recuperação. Foram incluídos "
            f"{resultado['episodios_incluidos_tempo_recuperacao']} episódios "
            f"e excluídos {resultado['episodios_excluidos_criticidade']}."
        )
        if resultado["episodios_perda_total_sem_trajetoria"] > 0:
            st.warning(
                f"{resultado['episodios_perda_total_sem_trajetoria']} ocorrência(s) "
                "atingiram 0,00 mca sem leitura positiva anterior dentro do episódio; "
                "por isso, não contribuíram para a média das trajetórias."
            )
    else:
        st.info(
            f"Não foi possível calcular a referência: foram identificados "
            f"{resultado['episodios_perda_total']} episódio(s) com 0,00 mca, "
            "mas nenhum contém uma trajetória positiva válida antes do zero. "
            "Sem referência, os episódios recuperados são mantidos no resumo "
            "temporal sem filtro."
        )

    if resultado["progressao_por_patamar"]:
        st.markdown("#### Progressão para perda total por patamar")
        dados_progressao = pd.DataFrame(resultado["progressao_por_patamar"])
        fig_progressao = px.line(
            dados_progressao,
            x="patamar_mca",
            y="percentual_perda_total",
            markers=True,
            title="Percentual de episódios que chegaram exatamente a 0,00 mca",
            labels={
                "patamar_mca": "Patamar atingido (mca)",
                "percentual_perda_total": "Progressão para perda total (%)",
            },
            hover_data={
                "episodios_que_atingiram": True,
                "episodios_com_desfecho_conhecido": True,
                "episodios_com_perda_total": True,
                "recuperaram_antes_de_zero": True,
                "episodios_inconclusivos": True,
                "percentual_perda_total": ":.1f",
            },
        )
        fig_progressao.update_yaxes(range=[0, 100], ticksuffix="%")
        fig_progressao.update_xaxes(autorange="reversed")
        fig_progressao.update_layout(height=360, hovermode="x unified")
        if referencia is not None:
            fig_progressao.add_vline(
                x=referencia,
                line_dash="dash",
                line_color="#DC2626",
                annotation_text=f"Pressão de referência: {fnumero(referencia)}",
                annotation_position="top",
            )
        st.plotly_chart(fig_progressao, use_container_width=True)

        tabela = dados_progressao.rename(columns={
            "patamar_mca": "Patamar de pressão (mca)",
            "episodios_que_atingiram": "Episódios que atingiram",
            "episodios_com_desfecho_conhecido": "Desfechos conhecidos",
            "episodios_com_perda_total": "Episódios com perda total (0,00)",
            "recuperaram_antes_de_zero": "Recuperaram antes de zero",
            "episodios_inconclusivos": "Inconclusivos",
            "percentual_perda_total": "Perda total (%)",
        })
        st.dataframe(tabela, hide_index=True, use_container_width=True)

    if tempo_medio is None:
        st.info(
            f"Foram identificados {resultado['episodios_detectados']} episódios "
            f"abaixo do P05: {resultado['episodios_recuperados']} chegaram à média; "
            f"{resultado['episodios_incluidos_tempo_recuperacao']} são elegíveis "
            f"para o cálculo e {resultado['episodios_excluidos_criticidade']} "
            "foram excluídos pela pressão de referência crítica, quando disponível. "
            "São necessários pelo menos três episódios elegíveis."
        )
    else:
        st.success(
            f"Tempo médio observado entre o início da queda abaixo do P05 e a "
            f"primeira medição que alcançou ou superou a média padrão: "
            f"{tempo_medio:.1f} minutos.".replace(".", ",")
        )

    fig = px.line(
        dados, x="data", y="pressao", markers=False,
        title=f"Faixa operacional — Logger {escolhido}",
        labels={"data": "Data/hora", "pressao": "Pressão (mca)"},
    )
    fig.add_hrect(
        y0=resultado["minimo"], y1=resultado["maximo"],
        fillcolor="green", opacity=0.12, line_width=0,
        annotation_text="Faixa padrão P05–P95", annotation_position="top left",
    )
    fig.add_hline(
        y=resultado["minimo"], line_dash="dash", line_color="#D97706",
        annotation_text="Mínimo padrão (P05)",
    )
    fig.add_hline(
        y=0.0, line_dash="dot", line_color="#DC2626",
        annotation_text="Perda total (0,00 mca)",
    )
    if referencia is not None:
        fig.add_hline(
            y=referencia, line_dash="dash", line_color="#DC2626",
            annotation_text=f"Referência crítica ({fnumero(referencia)} mca)",
        )
    fig.update_layout(hovermode="x unified", height=440)
    st.plotly_chart(fig, use_container_width=True)

    st.markdown("#### Episódios de queda e recuperação")
    if resultado["episodios"]:
        episodios = pd.DataFrame(resultado["episodios"]).rename(columns={
            "inicio": "Início da queda",
            "menor_pressao": "Menor pressão no episódio (mca)",
            "reducao_abaixo_minimo": "Quanto abaixo do P05 (mca)",
            "fim_observado": "Última medição observada",
            "recuperacao": "Retorno à média",
            "tempo_observado_min": "Tempo observado (min)",
            "tempo_recuperacao_min": "Tempo até a média (min)",
            "data_perda_total": "Momento da perda total",
            "pressao_media_trajetoria_perda_total_mca": "Média da trajetória até zero (mca)",
            "medicoes_trajetoria_ate_zero": "Medições até zero",
            "perda_total": "Atingiu exatamente 0,00 mca",
            "desfecho_progressao": "Desfecho da queda",
            "acima_pressao_referencia_critica": "Acima da referência crítica",
            "incluido_tempo_recuperacao": "Entra no cálculo do tempo",
            "status": "Situação do episódio",
        })
        st.dataframe(episodios, hide_index=True, use_container_width=True)
    else:
        st.info("Não foram identificados episódios abaixo do mínimo padrão (P05).")

    if resultado["tempo_medio_recuperacao_min"] is not None:
        st.markdown("#### Distribuição dos tempos de recuperação")
        st.dataframe(pd.DataFrame([{
            "Média (min)": resultado["tempo_medio_recuperacao_min"],
            "Mediana (min)": resultado["tempo_mediano_recuperacao_min"],
            "Percentil 90 (min)": resultado["tempo_p90_recuperacao_min"],
            "Maior tempo (min)": resultado["tempo_maximo_recuperacao_min"],
        }]), hide_index=True, use_container_width=True)

    st.caption(
        "Critérios: P05 = pressão mínima padrão; o episódio começa na primeira "
        "medição abaixo do P05 e termina na primeira leitura igual ou superior "
        "à média operacional. Perda total significa exclusivamente 0,00 mca. "
        "Para cada episódio com perda total, calcula-se a média de todas as "
        "leituras desde o início da queda até o primeiro zero, inclusive; a "
        "referência é a média dessas médias por episódio. Quando P05 = 0,00 mca, "
        "não se calcula referência crítica. Lacunas acima de 30 minutos "
        "interrompem episódios. A ferramenta não define nem dispara alarmes."
    )

    resumo = pd.DataFrame([{
        "Galaxia ID": escolhido,
        "Pressão mínima padrão P05 (mca)": resultado["minimo"],
        "Pressão média padrão (mca)": resultado["media"],
        "Pressão máxima padrão P95 (mca)": resultado["maximo"],
        "Menor pressão observada (mca)": resultado["menor_pressao_observada"],
        "Episódios abaixo do P05": resultado["episodios_detectados"],
        "Medições abaixo do P05": resultado["medicoes_abaixo_minimo"],
        "Medições abaixo do P05 (%)": resultado["percentual_medicoes_abaixo_minimo"],
        "Pressão de Referência Crítica (mca)": resultado["pressao_referencia_critica_mca"],
        "Episódios com perda total (0,00 mca)": resultado["episodios_perda_total"],
        "Trajetórias válidas até perda total": resultado["episodios_perda_total_com_trajetoria"],
        "Perdas totais sem trajetória válida": resultado["episodios_perda_total_sem_trajetoria"],
        "Episódios recuperados até a média": resultado["episodios_recuperados"],
        "Episódios incluídos no tempo de recuperação": resultado["episodios_incluidos_tempo_recuperacao"],
        "Episódios excluídos por criticidade": resultado["episodios_excluidos_criticidade"],
        "Episódios com desfecho inconclusivo": resultado["episodios_progressao_inconclusiva"],
        "Tempo médio até a média (min)": resultado["tempo_medio_recuperacao_min"],
        "Tempo mediano até a média (min)": resultado["tempo_mediano_recuperacao_min"],
        "P90 do tempo até a média (min)": resultado["tempo_p90_recuperacao_min"],
        "Maior tempo até a média (min)": resultado["tempo_maximo_recuperacao_min"],
        "Medições": resultado["quantidade"],
        "Dias": resultado["dias"],
    }])
    st.download_button(
        "⬇️ Exportar resumo da faixa operacional (CSV)",
        data=resumo.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"),
        file_name=f"faixa_operacional_resumo_{escolhido.replace('/', '_')}.csv",
        mime="text/csv",
        key="m4_logger_download_faixa_operacional",
    )
    if resultado["progressao_por_patamar"]:
        st.download_button(
            "⬇️ Exportar progressão para perda total por patamar (CSV)",
            data=pd.DataFrame(resultado["progressao_por_patamar"]).to_csv(
                index=False, sep=";", decimal=","
            ).encode("utf-8-sig"),
            file_name=f"faixa_operacional_progressao_zero_{escolhido.replace('/', '_')}.csv",
            mime="text/csv",
            key="m4_logger_download_progressao_zero_faixa_operacional",
        )
    if resultado["episodios"]:
        st.download_button(
            "⬇️ Exportar episódios de queda e recuperação (CSV)",
            data=pd.DataFrame(resultado["episodios"]).to_csv(
                index=False, sep=";", decimal=","
            ).encode("utf-8-sig"),
            file_name=f"faixa_operacional_episodios_{escolhido.replace('/', '_')}.csv",
            mime="text/csv",
            key="m4_logger_download_episodios_faixa_operacional",
        )



with st.sidebar:
    st.markdown("### 📡 Análise de Logger")
    st.caption(
        f"Usuário: **{st.session_state.get('usuario_logado', '')}**"
    )
    st.caption(
        f"Perfil: **{str(st.session_state.get('perfil', '')).upper()}**"
    )
    if st.button("⬅️ Ferramentas Operacionais", use_container_width=True):
        st.switch_page("pages/4_Ferramentas_Operacionais.py")
    if st.button("🏠 Menu Principal", use_container_width=True):
        st.switch_page("app.py")
    st.divider()
    # O manual oficial fica versionado no repositório, sem links públicos
    # ou armazenamento fora do PRISMA.
    caminho_manual = (
        Path(__file__).resolve().parent.parent
        / "manuais"
        / "Manual_de_Uso_Analise_de_Logger_PRISMA_COI_Aegea.pdf"
    )
    if caminho_manual.is_file():
        try:
            bytes_manual = caminho_manual.read_bytes()
            if not bytes_manual.startswith(b"%PDF"):
                raise ValueError("O arquivo do manual não é um PDF válido.")
            st.download_button(
                "📘 Baixar manual de utilização (PDF)",
                data=bytes_manual,
                file_name="Manual_de_Uso_Analise_de_Logger_PRISMA_COI_Aegea.pdf",
                mime="application/pdf",
                use_container_width=True,
                key="btn_download_manual_analise_logger",
            )
        except (OSError, ValueError):
            st.button(
                "📘 Manual indisponível",
                disabled=True,
                use_container_width=True,
                key="btn_manual_indisponivel",
            )
            st.caption("Falha ao carregar o manual. Verifique o arquivo em manuais/.")
    else:
        st.button(
            "📘 Baixar manual de utilização (PDF)",
            disabled=True,
            use_container_width=True,
            key="btn_manual_nao_publicado",
        )
        st.caption("Manual ainda não publicado em manuais/.")
    st.divider()
    st.caption(
        "Análises por upload, sem gravação de arquivos no PRISMA. "
        "Os resultados descrevem somente os dados enviados."
    )

st.title("📡 Análise de Logger")
st.caption("Módulo 4 — Ferramentas Operacionais")
st.divider()
aba_monitor, aba_analise, aba_faixa = st.tabs(["📈 Monitor de Variação", "📉 Análise de Comportamento", "📏 Análise de Faixa Operacional"])
with aba_monitor:
    _monitor()
with aba_analise:
    _comportamento()
with aba_faixa:
    _faixa_operacional()
