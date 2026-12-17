"""Análise de comportamento do M4.4 para a Consulta Operacional experimental."""
import pandas as pd
import plotly.express as px
import streamlit as st

from logger_monitor_core import ErroBaseLogger
from logger_lote_core import catalogar_historicos, analisar_selecionado


def fnumero(valor, unidade="mca", com_sinal=False):
    if pd.isna(valor):
        return "—"
    numero = f"{float(valor):+.2f}" if com_sinal else f"{float(valor):.2f}"
    return numero.replace(".", ",") + " " + unidade


def _arquivos(uploaded):
    return tuple((f.name, f.getvalue()) for f in uploaded)


@st.cache_data(ttl=600, max_entries=3, show_spinner=False)
def _catalogar_uploads_historicos(arquivos):
    # Somente leitura e agrupamento: o diagnóstico é calculado para o ID
    # selecionado depois, sem processar desnecessariamente todo o catálogo.
    return catalogar_historicos(arquivos)


def _campo_limite_local(sufixo):
    habilitado = st.checkbox(
        "Utilizar limite mínimo operacional específico (opcional)",
        value=False,
        key=f"lab8_logger_limite_habilitado_{sufixo}",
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
        key=f"lab8_logger_limite_valor_{sufixo}",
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
        mime="text/plain", key="lab8_logger_download_analisador_selecionado",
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
                      key=f"lab8_dia_{logger}")
    padrao = (dados.data.max() - pd.Timedelta(minutes=29)).floor("5min")
    hora = b.time_input("Início da faixa", value=padrao.time() if padrao.date() == dias[0] else dt.time(0, 0), step=300, key=f"lab8_hora_{logger}")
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
                       file_name=f"analise_faixa_{inicio:%Y%m%d_%H%M}.txt", mime="text/plain", key="lab8_txt_faixa")


def exibir_comportamento():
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
        key="lab8_logger_historicos_seletor",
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
        key="lab8_logger_seletor_comportamento",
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
                    horizontal=True, key="lab8_periodo_comportamento")
    if modo == "Faixa de 30 minutos":
        _mostrar_30min(dados, escolhido, limite)
    else:
        _mostrar_diagnostico(dados, diagnostico, escolhido)
