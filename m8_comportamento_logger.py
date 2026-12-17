"""Análise de comportamento do M4.4 para a Consulta Operacional."""
import pandas as pd
import plotly.express as px
import streamlit as st

from logger_monitor_core import ErroBaseLogger
from logger_lote_core import catalogar_historicos
from logger_comportamento_core import extrair_historico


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
        key=f"m8_comportamento_logger_limite_habilitado_{sufixo}",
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
        key=f"m8_comportamento_logger_limite_valor_{sufixo}",
        help="O valor é apenas ilustrativo até ser informado e confirmado pelo operador.",
    )


def _avaliar(dados, inicio, fim, instante=None):
    """Faixa [início, fim) ou leitura pontual com referência histórica de ±30 min."""
    pontual = instante is not None
    atual = dados.loc[dados.data.eq(instante) if pontual else dados.data.between(inicio, fim, inclusive="left")]
    if atual.empty:
        raise ValueError("Nenhuma leitura válida na faixa selecionada.")
    # Alinhar pelo início mantém as janelas que atravessam a meia-noite.
    anteriores = dados.loc[dados.data < inicio].copy()
    offset = inicio - inicio.normalize()
    deslocado = anteriores.data - offset
    hist = anteriores.loc[(deslocado - deslocado.dt.normalize()) < fim - inicio].copy()
    hist["dia"] = deslocado.loc[hist.index].dt.normalize()
    zeros = hist.pressao.eq(0)
    dias_zero = hist.loc[zeros, "dia"].nunique()
    dias = hist.dia.nunique()
    positivas = hist.loc[hist.pressao.gt(0)]
    if pontual:
        amostra = positivas.pressao
        n_dias, n_med = positivas.dia.nunique(), len(positivas)
    else:
        diarios = positivas.groupby("dia").pressao.agg(["mean", "size"])
        diarios = diarios.loc[diarios["size"] >= 2]
        amostra = diarios["mean"]
        n_dias, n_med = len(amostra), int(diarios["size"].sum())
    media = float(atual.pressao.mean())
    minima = float(atual.pressao.min())
    mediana = inferior = superior = percentual = None
    classe = "Histórico insuficiente"
    if n_dias >= 5 and n_med >= 25:
        mediana = float(amostra.median())
        q05, q95 = amostra.quantile([.05, .95])
        margem = max(.8, .07 * (q95 - q05))
        inferior, superior = max(0., q05 - margem), q95 + margem
        percentual = 100 * (media - mediana) / mediana
        if media < inferior:
            classe = "Abaixo do padrão histórico"
        elif media > superior or (amostra.sub(media).abs() <= margem).mean() < .1:
            classe = "Comportamento atípico"
        else:
            classe = "Compatível com o histórico"
    if minima == 0:
        classe = "Falha de abastecimento"
    elif not pontual and len(atual) < 2:
        raise ValueError("Uma leitura isolada não caracteriza a faixa. Escolha outro intervalo.")
    return dict(atual=atual, media=media, minima=minima, mediana=mediana, inferior=inferior,
                superior=superior, percentual=percentual, classe=classe, dias=dias,
                dias_zero=dias_zero, n_dias=n_dias, n_med=n_med)


def _parecer(r, dados, limite, cliente, vizinho):
    from logger_diagnostico_operacional import _janela_contigua, _ultima_janela
    atual = r["atual"]
    final = atual.iloc[-1]
    base = dados.loc[dados.data <= final.data]
    classe = r["classe"]
    textos = [f"A pressão mínima foi de {fnumero(r['minima'])} às "
              f"{atual.loc[atual.pressao.idxmin(), 'data']:%H:%M}. A última leitura "
              f"às {final.data:%H:%M} registrou {fnumero(final.pressao)}."]
    if r["mediana"] is None:
        textos.append("A referência exige 5 dias e 25 medições positivas. Na análise por faixa, cada dia deve ter ao menos duas leituras positivas.")
    else:
        textos.append(f"A diferença em relação à mediana histórica foi de "
                      f"{fnumero(r['media'] - r['mediana'], com_sinal=True)}. "
                      "O intervalo habitual usa os percentis 5 e 95 com margem de tolerância. "
                      "A compatibilidade também exige que ao menos 10% da amostra esteja próxima do valor observado.")
    if r["minima"] == 0:
        textos.append(f"Foram registradas {int(atual.pressao.eq(0).sum())} medições de 0 mca no ponto monitorado. "
                      "A recorrência histórica não descaracteriza a falha. Verifique a extensão e os eventos relacionados.")
    elif classe == "Compatível com o histórico":
        textos.append("O logger segue o padrão desse horário. Esse resultado isolado não justifica deslocamento ao ativo e não comprova pressão adequada no imóvel.")
    elif classe == "Abaixo do padrão histórico":
        textos.append("Há indício de redução no ponto monitorado. Confira outros loggers, reclamações e eventos do setor antes de direcionar a equipe.")
    elif classe == "Comportamento atípico":
        textos.append("O valor está acima da faixa habitual." if r["media"] > r["superior"] else
                      "O valor está dentro da faixa ampliada, mas ocorreu com pouca frequência.")
        textos.append("Compare com outros loggers e reclamações do setor.")
    else:
        textos.append("Os dados não permitem concluir se a pressão é habitual.")
    if limite is not None:
        textos.append(f"Limite local de {fnumero(limite)}. "
                      f"{int((atual.pressao < limite).sum())} de {len(atual)} leituras abaixo dele.")
    recente = _ultima_janela(base)
    if len(recente) >= 2:
        delta = final.pressao - recente.pressao.iloc[0]
        amplitude = recente.pressao.max() - recente.pressao.min()
        movimento = ("queda" if delta < 0 else "elevação") if abs(delta) >= 3 else (
            "oscilação" if amplitude >= 3 else "sem variação relevante")
        textos.append(f"Tendência complementar nos últimos 90 minutos ({recente.data.iloc[0]:%H:%M}–{final.data:%H:%M}) · "
                      f"{movimento}, variação líquida de {fnumero(delta, com_sinal=True)} e amplitude de {fnumero(amplitude)}.")
        if recente.data.diff().gt(pd.Timedelta(minutes=30)).any():
            textos.append("Há lacunas superiores a 30 minutos entre leituras recentes.")
    else:
        textos.append("Leituras recentes insuficientes para avaliar a tendência.")
    if final.pressao == 0 or r["inferior"] is not None:
        zero = final.pressao == 0
        n, duracao = _janela_contigua(base, lambda p: p == 0 if zero else p < r["inferior"])
        if n >= 3 and duracao >= 15:
            textos.append(f"As últimas {n} medições ficaram {'em zero' if zero else 'abaixo do limite histórico da faixa'} por {duracao:.0f} minutos.")
    zeros = base.loc[base.data.ge(final.data - pd.Timedelta(hours=12)) & base.pressao.eq(0)]
    if not zeros.empty and final.pressao > 0:
        marca = zeros.data.iloc[-1]
        depois = base.loc[base.data > marca].tail(2)
        recuperou = (len(depois) == 2 and depois.pressao.ge(max(5, r["inferior"] or 0)).all()
                     and depois.data.diff().iloc[-1] <= pd.Timedelta(minutes=30))
        textos.append(f"Após o zero de {marca:%d/%m às %H:%M}, " +
                      ("há sinal de recuperação nas duas leituras finais." if recuperou else
                       "a recuperação sustentada ainda é inconclusiva."))
    if cliente is not None or vizinho is not None:
        campo = cliente if cliente is not None else vizinho
        textos.append(f"Vistoria · Cliente {fnumero(cliente)} | Vizinho {fnumero(vizinho)}. "
                      f"Referência de campo usada: {'cliente' if cliente is not None else 'vizinho'}. "
                      f"Diferença para o logger no intervalo: {fnumero(campo-r['media'], com_sinal=True)}.")
        if campo == 0:
            textos.append("A vistoria registrou falta de abastecimento no ponto medido.")
        if cliente is not None and vizinho is not None:
            if cliente < vizinho:
                textos.append("Pressão inferior à do vizinho. Verifique possível restrição no imóvel ou ramal.")
            elif cliente == vizinho:
                textos.append("As duas medições coincidem, reforçando a hipótese de uma condição comum no trecho.")
            else:
                textos.append("A pressão do vizinho foi inferior à do cliente.")
        if classe == "Compatível com o histórico" and campo < r["inferior"]:
            textos.append("A medição de campo está abaixo da referência do logger. Verifique diferenças de cota, trecho e possíveis restrições locais.")
        elif classe == "Compatível com o histórico" and campo <= r["superior"] and campo > 0:
            textos.append("A pressão de campo também está na faixa habitual do logger.")
        elif campo > 0 and classe == "Abaixo do padrão histórico" and campo < r["inferior"]:
            textos.append("Ambos os pontos estão abaixo da referência do logger. Investigue uma possível alteração comum ao setor.")
    textos.append("Confirme se o logger representa o imóvel pela rede, cota e setor hidráulico. A proximidade geográfica sozinha não identifica o ativo responsável.")
    return "\n\n".join(textos)


def _painel(dados, logger, limite, modo):
    import datetime as dt
    negativos = int(dados.pressao.lt(0).sum())
    if negativos:
        st.warning(f"{negativos} leituras negativas descartadas como inválidas, sem conversão para zero.")
    dados = dados.loc[dados.pressao.ge(0)].copy()
    if dados.empty:
        st.warning("Sem pressões válidas.")
        return
    ultimo = dados.data.max()
    pontual = modo == "Última leitura"
    cliente = vizinho = None
    instante = None
    if pontual:
        instante = ultimo
        inicio = ultimo.floor("min") - pd.Timedelta(minutes=30)
        fim = inicio + pd.Timedelta(minutes=61)
        rotulo = f"Última leitura · {ultimo:%d/%m/%Y %H:%M}"
    else:
        visita = st.checkbox("Usar horário da vistoria", key="m8_comportamento_vistoria",
                             help="Inclui os 30 minutos anteriores até o instante da vistoria, sem usar leituras posteriores.")
        prefixo = f"m8_comportamento_{logger}_{visita}"
        padrao = ultimo.floor("min") if visita else (ultimo - pd.Timedelta(minutes=29)).floor("5min")
        a, b = st.columns(2)
        dia = a.date_input("Data da vistoria" if visita else "Data da análise", value=padrao.date(),
                           format="DD/MM/YYYY", key=prefixo+"_dia")
        hora = b.time_input("Hora da vistoria" if visita else "Início da faixa", value=padrao.time(),
                            step=60 if visita else 300, key=prefixo+"_hora")
        if dia is None or hora is None:
            return
        marco = pd.Timestamp(dt.datetime.combine(dia, hora), tz=dados.data.dt.tz)
        inicio = marco - pd.Timedelta(minutes=30) if visita else marco
        fim = inicio + pd.Timedelta(minutes=30)
        rotulo = f"{inicio:%d/%m/%Y %H:%M} até {fim:%d/%m/%Y %H:%M}"
        if visita:
            rotulo = "Vistoria · " + rotulo + " (início exclusivo, fim incluído)"
            a, b = st.columns(2)
            chave = prefixo + str(marco)
            cliente = a.number_input("Cliente (mca) · opcional", min_value=0., value=None, step=.1, key=chave+"_c")
            vizinho = b.number_input("Vizinho (mca) · opcional", min_value=0., value=None, step=.1, key=chave+"_v")
            inicio += pd.Timedelta(nanoseconds=1)
            fim += pd.Timedelta(nanoseconds=1)
        else:
            rotulo += " (fim exclusivo)"
    st.caption(rotulo)
    try:
        r = _avaliar(dados, inicio, fim, instante)
    except ValueError as erro:
        st.warning(str(erro))
        return
    atual = r["atual"]
    faixa = "—" if r["inferior"] is None else f"{r['inferior']:.2f} a {r['superior']:.2f} mca".replace(".", ",")
    freq = f"{100*r['dias_zero']/r['dias']:.1f}%".replace(".", ",") if r["dias"] else "—"
    metricas = [("Última pressão" if pontual else "Pressão média", fnumero(r["media"])),
                ("Pressão mínima", fnumero(r["minima"])), ("Mediana histórica", fnumero(r["mediana"])),
                ("Faixa habitual", faixa), ("Desvio percentual", fnumero(r["percentual"], "%", True)),
                ("Dias com zero", freq)]
    for i in (0, 3):
        for coluna, (nome, valor) in zip(st.columns(3), metricas[i:i+3]):
            coluna.metric(nome, valor)
    ref = (f"{r['dias_zero']} de {r['dias']} dias anteriores com zero. Referência de pressão positiva calculada com "
           f"{r['n_med']} medições em {r['n_dias']} dias. " +
           ("Janela histórica de ±30 minutos." if pontual else "Mediana das médias diárias da mesma faixa."))
    st.caption(ref)
    st.markdown("#### Diagnóstico operacional")
    classe = r["classe"]
    aviso = {"Compatível com o histórico":st.success, "Falha de abastecimento":st.error,
             "Histórico insuficiente":st.info}.get(classe, st.warning)
    aviso(classe + " · Logger " + str(logger))
    texto = _parecer(r, dados, limite, cliente, vizinho)
    if not pontual:
        gaps = pd.Series([inicio,*atual.data,fim]).diff()
        if gaps.max() > pd.Timedelta(minutes=10):
            texto += "\n\nCobertura parcial ou espaçada. Confira os horários das leituras."
    st.write(texto)
    curva = dados if pontual else dados.loc[dados.data.between(inicio-pd.Timedelta(minutes=90), fim, inclusive="left")]
    fig = px.line(curva, x="data", y="pressao", markers=not pontual, title=f"Pressão — {logger}",
                  labels={"data":"Data/hora", "pressao":"Pressão (mca)"})
    if not pontual:
        fig.add_vrect(x0=inicio.floor("s").to_pydatetime(), x1=fim.floor("s").to_pydatetime(),
                      fillcolor="#16b8ac", opacity=.22, line_width=0)
    fig.update_layout(hovermode="x unified", height=420)
    st.plotly_chart(fig, use_container_width=True)
    with st.expander("Ver medições utilizadas"):
        st.dataframe((dados if pontual else atual).rename(columns={"data":"Data/hora","pressao":"Pressão (mca)"}),
                     hide_index=True, use_container_width=True)
    saida = "\n".join([f"Logger {logger}",rotulo,classe,*[f"{n}: {v}" for n,v in metricas],ref,texto])
    st.download_button("⬇️ Exportar diagnóstico individual (TXT)", data=saida.encode("utf-8"),
                       file_name=f"diagnostico_{atual.data.iloc[-1]:%Y%m%d_%H%M}.txt", mime="text/plain", key="m8_comportamento_txt")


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
        key="m8_comportamento_logger_historicos_seletor",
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
        key="m8_comportamento_logger_seletor_comportamento",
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
        dados, nome_coluna, _ = extrair_historico(
            catalogo[escolhido], None if escolhido.startswith("Arquivo: ") else escolhido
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
                    horizontal=True, key="m8_comportamento_periodo_comportamento")
    _painel(dados, escolhido, limite, modo)
