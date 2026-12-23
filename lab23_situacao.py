"""Painel de leitura exclusivo da réplica administrativa do Hub."""
from datetime import datetime
import logging
import streamlit as st

from auth import tem_acesso_modulo
import lab23_dados as dados

# Chave, módulo, título, ícone, destaque e critério exibido no detalhe.
CARTOES = [
    ("abertas", "3", "Concentrações a direcionar", "near_me", "#ef5665",
     "Concentrações de hoje sem ficha vinculada ou com ficha pendente. Apenas serviços 146003 e 146008."),
    ("pressao", "1", "Bairros com baixa pressão", "water_drop", "#ed9136",
     "Bairros por município com medição de hoje entre 0 e menos de 10 mca."),
    ("eventos", "3", "Eventos em andamento", "construction", "#d4a324",
     "Registros classificados pelo Farol como em andamento, inclusive os iniciados em dias anteriores."),
    ("recuperacao", "9", "Bairros em recuperação", "monitor_heart", "#5291f6",
     "Bairros com todos os apontamentos abertos em recuperação. Somente nesta sessão do Módulo 9."),
    ("minhas", "10", "Minhas pendências", "assignment_ind", "#9774ee",
     "Pendências abertas direcionadas a você, independentemente da data de criação."),
    ("fechadas", "3", "Concentrações concluídas", "task_alt", "#1cb58b",
     "Concentrações de hoje com ficha vinculada concluída no Farol. A conclusão não comprova normalização da pressão."),
]


@st.cache_data(ttl=300, max_entries=64, show_spinner=False)
def _ler(fonte, dia, usuario, ciclo):
    if fonte == "farol":
        valor = dados.consultar_farol(dia)
    elif fonte == "pressao":
        valor = dados.consultar_pressao(dia)
    elif fonte == "eventos":
        valor = dados.consultar_eventos()
    elif fonte == "minhas":
        valor = dados.consultar_pendencias(usuario)
    else:
        raise ValueError("Fonte indisponível")
    return valor, datetime.now(dados.FUSO).strftime("%H:%M:%S")


def _consultar(permissoes, usuario, agora, ciclo):
    valores, horas, avisos = {}, {}, {}
    for fonte, modulo in (("minhas","10"), ("pressao","1"), ("eventos","3"), ("farol","3"), ("recuperacao","9")):
        if modulo not in permissoes:
            continue
        try:
            if fonte == "recuperacao":
                valores[fonte] = dados.recuperacao(st.session_state.get("pd_comunicados", {}), usuario)
                horas[fonte] = datetime.now(dados.FUSO).strftime("%H:%M:%S")
                continue
            valor, hora = _ler(fonte, agora.date(), usuario, ciclo)
            if fonte == "farol":
                valores["abertas"], valores["fechadas"], valores["revisao"] = valor
                horas["abertas"] = horas["fechadas"] = hora
            elif fonte == "pressao":
                valores[fonte], faltantes = valor
                if faltantes:
                    avisos[fonte] = f"{faltantes} medição(ões) abaixo de 10 mca sem bairro ou município ficaram fora da contagem."
            else:
                valores[fonte] = valor
            horas[fonte] = hora
        except Exception:
            logging.exception("Leitura do painel de teste indisponível (%s)", fonte)
    return valores, horas, avisos


def _estilo_indicadores():
    # O Streamlit envolve o botão do popover em contêineres intermediários.
    cores = "".join(
        f".st-key-lab23_kpi_{chave} {{ --lab-acento: {cor}; }}"
        for chave, _, _, _, cor, _ in CARTOES
    )
    st.html("<style>" + cores + """
    [class*="st-key-lab23_kpi_"] button,
    .st-key-lab23_atualizar button {
        background: var(--sai-surface) !important;
        color: var(--sai-text) !important;
        border: 1px solid var(--sai-border) !important;
        border-radius: 12px !important;
        transition: border-color .15s ease, box-shadow .15s ease;
    }
    [class*="st-key-lab23_kpi_"] button {
        width: 100%; min-height: 76px !important; height: auto !important;
        padding: 12px 16px !important; text-align: left;
        justify-content: flex-start !important;
        border-left: 4px solid var(--lab-acento) !important;
    }
    [class*="st-key-lab23_kpi_"] button *,
    .st-key-lab23_atualizar button * {
        color: var(--sai-text) !important;
    }
    [class*="st-key-lab23_kpi_"] button p {
        font-size: 14px !important; font-weight: 550; line-height: 1.35;
        white-space: normal; text-align: left;
    }
    [class*="st-key-lab23_kpi_"] button strong {
        font-size: 26px !important; font-weight: 750 !important;
        vertical-align: middle; margin-right: 8px; font-variant-numeric: tabular-nums;
    }
    [class*="st-key-lab23_kpi_"] button:is(:hover,:focus-visible,[aria-expanded="true"]),
    .st-key-lab23_atualizar button:is(:hover,:focus-visible) {
        border-color: var(--lab-acento, #5291f6) !important;
        box-shadow: var(--sai-shadow) !important;
    }
    .st-key-lab23_atualizar button {min-height: 40px; font-weight: 600}
    </style>""")


def _cartao(config, caminho, valores, horas, avisos):
    chave, modulo, titulo, icone, _, legenda = config
    linhas = valores.get(chave)
    total = "—" if linhas is None else str(len(linhas))
    with st.container(key="lab23_kpi_" + chave):
        with st.popover(f"**{total}**  {titulo}", icon=f":material/{icone}:", width="stretch"):
            st.markdown(f"**{titulo}**")
            st.caption(legenda)
            if linhas is None:
                st.warning("Fonte indisponível. Tente atualizar o painel.")
            elif linhas:
                st.dataframe(linhas, hide_index=True, width="stretch", height=min(320, 38 + len(linhas)*36))
            else:
                st.caption("Nenhum registro para este critério.")
            if chave in avisos:
                st.caption(avisos[chave])
            if chave in horas:
                st.caption("Consulta do painel às " + horas[chave])
            st.page_link(caminho, label=f"Abrir módulo {modulo}", icon=":material/open_in_new:")


@st.fragment(run_every=300)
def painel(destinos):
    try:
        _renderizar(destinos)
    except Exception:
        logging.exception("Falha na atualização do painel experimental")
        st.warning("Painel indisponível. Use os cartões de acesso abaixo.")


def _renderizar(destinos):
    if st.session_state.get("perfil") != "admin" or not tem_acesso_modulo("teste"):
        return
    usuario = st.session_state.get("prisma_usuario_id")
    if not usuario:
        return
    permissoes = {m for m in ("1","3","9","10") if m in destinos and tem_acesso_modulo(m)}
    agora = datetime.now(dados.FUSO)
    _estilo_indicadores()
    esq, direita = st.columns([4, 1], vertical_alignment="center")
    esq.markdown('<div class="sai-section-eyebrow">AMBIENTE DE TESTE &nbsp; / &nbsp; SOMENTE LEITURA</div>'
                 '<div class="sai-section-title">Situação operacional</div>', unsafe_allow_html=True)
    if direita.button("Atualizar", icon=":material/refresh:", width="stretch", key="lab23_atualizar",
                      help="Refaz as consultas do painel. As bases compartilhadas podem usar leituras dos últimos 55 segundos."):
        st.session_state["lab23_ciclo"] = agora.timestamp()
    st.caption(f"{agora:%d/%m/%Y} · Atualização a cada 5 minutos · Selecione um indicador para consultar os registros.")
    # O ciclo muda a cada intervalo e em cada atualização manual, sem apagar caches de produção.
    ciclo = (int(agora.timestamp() // 300), st.session_state.get("lab23_ciclo", 0))
    with st.spinner("Consultando as bases operacionais…"):
        valores, horas, avisos = _consultar(permissoes, usuario, agora, ciclo)
    visiveis = [c for c in CARTOES if c[1] in permissoes]
    for i in range(0, len(visiveis), 3):
        for col, config in zip(st.columns(3), visiveis[i:i+3]):
            with col:
                _cartao(config, destinos[config[1]], valores, horas, avisos)
    if any(c[0] not in valores for c in visiveis):
        st.caption("— indica que não foi possível consultar a fonte. Os demais indicadores continuam disponíveis.")
    if valores.get("revisao"):
        with st.expander(f"Vínculos a conferir no Farol ({len(valores['revisao'])})"):
            st.caption("Estas concentrações ficaram fora das contagens de pendentes e concluídas.")
            st.dataframe(valores["revisao"], hide_index=True, width="stretch")
    if "9" in permissoes:
        st.caption("Recuperação considera somente os registros desta sessão no Módulo 9.")
