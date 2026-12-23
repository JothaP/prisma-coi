"""Lista compartilhada do Módulo 10."""
from datetime import datetime, timezone, timedelta
from html import escape
import logging
from time import monotonic
import unicodedata
from zoneinfo import ZoneInfo

import streamlit as st

from auth import pode_executar_acao, tem_acesso_modulo
from prisma_backend import ErroPRISMA, _tabela

TABELA = "prisma_pendencias"
FUSO = ZoneInfo("America/Fortaleza")


@st.cache_data(ttl=15, show_spinner=False)
def _total():
    linha = _tabela(TABELA + "_total", params={"select": "total,destinatarios,sem_confirmacao"})[0]
    return int(linha["total"]), frozenset(linha["destinatarios"] or []), frozenset(linha.get("sem_confirmacao") or [])


def destinatarios_ativos():
    perfis = consultar("prisma_perfis", {"select": "id,nome", "status": "eq.ativo",
                                         "perfil": "in.(admin,usuario)", "order": "nome.asc,id.asc"})
    return {p["id"]: nome(p, "nome") for p in perfis}


def aviso_no_sino():
    if not tem_acesso_modulo("10"):
        return
    try:
        total, destinatarios, sem_confirmacao = _total()
    except Exception:
        logging.exception("Contagem de pendências indisponível")
        return
    if total:
        texto = "1 pendência" if total == 1 else f"{total} pendências"
        usuario = str(st.session_state.get("prisma_usuario_id"))
        pessoal = usuario in destinatarios
        piscar = usuario in sem_confirmacao
        ajuda = "Há pendências direcionadas a você" if pessoal else "Abrir Pendências"
        chave = "m10_aviso_pessoal" if pessoal else "m10_aviso"
        if piscar:
            chave = "m10_aviso_novo"
            ajuda = "Você tem pendências para marcar como visualizadas."
        with st.container(key=chave):
            if st.button(texto, icon=":material/pending_actions:", key="m10_abrir",
                         help=ajuda):
                st.switch_page("pages/10_Pendencias.py")
        return piscar


def consultar(tabela, filtros):
    if not tem_acesso_modulo("10"):
        raise ErroPRISMA("Sem acesso a Pendências.")
    resultado = []
    while True:
        lote = _tabela(tabela, params={**filtros, "offset": len(resultado), "limit": 500})
        resultado.extend(lote)
        if len(lote) < 500:
            return resultado


def abertas():
    return consultar(TABELA + "_lista", {"order": "criado_em.asc,id.asc", "atendido_em": "is.null"})


@st.cache_data(ttl=15, max_entries=12, show_spinner=False)
def _historico(dia):
    inicio = datetime.combine(dia, datetime.min.time(), tzinfo=FUSO)
    fim = inicio + timedelta(days=1)
    return consultar(TABELA + "_historico", {
        "atendido_em": ["gte." + inicio.isoformat(), "lt." + fim.isoformat()],
        "order": "atendido_em.desc,id.asc,versao.desc",
    })


def normalizar(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold()) if not unicodedata.combining(c))


def filtrar(itens, busca, criador, atendente):
    termo = normalizar(busca.strip())
    return [r for r in itens
            if (not criador or r["criado_por"] == criador)
            and (not atendente or r["atendido_por"] == atendente)
            and termo in normalizar(r["titulo"] + " " + r["descricao"])]


def nome(item, campo):
    return (item.get(campo) or "").strip() or "Perfil indisponível"


def filtro_pessoa(coluna, rotulo, itens, campo, pessoa):
    nomes = {r[campo]: nome(r, pessoa) for r in itens}
    opcoes = sorted(nomes, key=lambda k: normalizar(nomes[k]))
    return coluna.selectbox(rotulo, opcoes, index=None, placeholder="Todos",
                            format_func=nomes.get, key="m10_filtro_" + campo)


@st.dialog("Histórico de pendências", width="large")
def historico():
    if not tem_acesso_modulo("10"):
        st.error("Sem acesso ao histórico.")
        return
    hoje = datetime.now(FUSO).date()
    calendario, pesquisa = st.columns([1, 2])
    dia = calendario.date_input("Data de atendimento", value=hoje, max_value=hoje,
                                format="DD/MM/YYYY", key="m10_data")
    busca = pesquisa.text_input("Pesquisar", placeholder="Título ou descrição", key="m10_busca")
    if not dia:
        return
    try:
        itens = _historico(dia)
    except ErroPRISMA:
        logging.exception("Histórico de pendências indisponível")
        st.error("Não foi possível consultar o histórico.")
        return
    if not itens:
        st.info("Nenhum atendimento nesta data.")
        return
    esq, direita = st.columns(2)
    criador = filtro_pessoa(esq, "Criada por", itens, "criado_por", "criador")
    atendente = filtro_pessoa(direita, "Atendida por", itens, "atendido_por", "atendente")
    registros = filtrar(itens, busca, criador, atendente)
    if not registros:
        st.info("Nenhum atendimento corresponde aos filtros.")
        return
    st.caption("1 atendimento" if len(registros) == 1 else f"{len(registros)} atendimentos")
    editar = pode_executar_acao("10", "editar")
    estilo_registros()
    for item in registros:
        with st.container(border=True):
            if item.get("reaberto_em"):
                st.html(registro_html(item))
                continue
            texto, acao = st.columns([4, 1], vertical_alignment="center")
            texto.html(registro_html(item))
            if acao.button("Reabrir", key=f"m10_reabrir_{item['id']}_{item['versao']}",
                           disabled=not editar, help="Devolver à lista em aberto e preservar este atendimento"):
                gravar("Pendência reaberta. Atendimento anterior preservado.", item, reabrir=True)


def pode_confirmar(item):
    return bool(item and item.get("direcionado_a")
                and item["direcionado_a"] == str(st.session_state.get("prisma_usuario_id"))
                and not item.get("atendido_em") and not item.get("visualizado_em"))


def salvar(item=None, titulo="", descricao="", *, atender=False, reabrir=False, visualizar=False, direcionado_a=None):
    acao = "editar" if item else "criar"
    if not pode_executar_acao("10", acao):
        raise ValueError("Você não tem permissão para esta ação.")
    autor = str(st.session_state["prisma_usuario_id"])
    dados = {"atualizado_por": autor}
    if visualizar:
        if atender or reabrir or not pode_confirmar(item):
            raise ValueError("Somente o destinatário pode confirmar uma leitura pendente.")
        dados["visualizado_em"] = datetime.now(timezone.utc).isoformat()
    elif reabrir:
        if not item or not item.get("atendido_em") or item.get("reaberto_em") or atender:
            raise ValueError("Este atendimento não pode ser reaberto.")
        dados.update(atendido_em=None, atendido_por=None)
    elif atender:
        if not item:
            raise ValueError("Selecione uma pendência.")
        dados.update(atendido_por=autor, atendido_em=datetime.now(timezone.utc).isoformat())
    else:
        if not titulo.strip():
            raise ValueError("Informe o título da pendência.")
        if direcionado_a and direcionado_a != (item or {}).get("direcionado_a") and direcionado_a not in destinatarios_ativos():
            raise ValueError("Destinatário indisponível. Selecione outro perfil ativo.")
        dados.update(titulo=titulo.strip(), descricao=descricao.strip(), direcionado_a=direcionado_a)
    filtros = {"select": "id"}
    if visualizar:
        filtros.update(direcionado_a="eq." + autor, visualizado_em="is.null")
    if item:
        filtros.update(id="eq." + item["id"], versao=f"eq.{item['versao']}", atendido_em="not.is.null" if reabrir else "is.null")
        dados.update(versao=item["versao"] + 1,
                     atualizado_em=dados.get("atendido_em") or datetime.now(timezone.utc).isoformat())
    else:
        dados["criado_por"] = autor
    retorno = _tabela(TABELA, method="PATCH" if item else "POST", params=filtros,
                      payload=dados, prefer="return=representation")
    _total.clear()
    _historico.clear()
    if not retorno:
        raise ValueError("Outra pessoa já atualizou esta pendência. Atualize a lista antes de continuar.")


def gravar(mensagem, *args, fechar_editor=False, **kwargs):
    try:
        salvar(*args, **kwargs)
    except ValueError as erro:
        st.warning(str(erro))
    except ErroPRISMA:
        logging.exception("Falha ao salvar pendência")
        st.error("Não foi possível confirmar a gravação. Atualize a lista antes de tentar novamente.")
    else:
        if fechar_editor:
            _fechar_editor()
        else:
            st.session_state.pop("m10_pausa", None)
        st.session_state["m10_mensagem"] = mensagem
        st.rerun()


def _abrir_editor(itens, item=None):
    # Remonta a página sem o fragmento periódico antes de abrir o diálogo.
    st.session_state["m10_pausa"] = {
        "usuario": st.session_state["prisma_usuario_id"], "itens": itens, "abrir": item,
    }
    st.rerun()


def _fechar_editor():
    pausa = st.session_state.get("m10_pausa")
    if pausa is not None:
        pausa["retomar"] = monotonic() + 5


@st.dialog("Pendência", on_dismiss=_fechar_editor)
def formulario(item=None):
    if not pode_executar_acao("10", "editar" if item else "criar"):
        st.error("Sem permissão para esta ação.")
        return
    atual = item or {}
    st.subheader("Editar pendência" if item else "Nova pendência")
    try:
        pessoas = destinatarios_ativos()
    except ErroPRISMA:
        st.error("Não foi possível consultar os destinatários. Abra o formulário novamente.")
        return
    anterior = atual.get("direcionado_a")
    if anterior and anterior not in pessoas:
        pessoas[anterior] = nome(atual, "destinatario") + " (inativo)"
    opcoes = ["", *pessoas]
    rotulos = {uid: valor if list(pessoas.values()).count(valor) == 1 else f"{valor} · {uid[:6]}"
               for uid, valor in pessoas.items()}
    rotulos[""] = "Sem direcionamento"
    with st.form(f"m10_form_{atual.get('id', 'nova')}_{atual.get('versao', 0)}"):
        titulo = st.text_input("Título", value=atual.get("titulo", ""), max_chars=150,
                               placeholder="Ex. Validar registro no Gurupi")
        destino = st.selectbox("Direcionado a", opcoes, index=opcoes.index(anterior or ""),
                               format_func=rotulos.get)
        descricao = st.text_area("Descrição (opcional)", value=atual.get("descricao", ""),
                                 max_chars=4000, height=160)
        if st.form_submit_button("Salvar alterações" if item else "Criar pendência",
                                 type="primary", width="stretch"):
            gravar("Pendência atualizada." if item else "Pendência criada.", item, titulo, descricao, direcionado_a=destino or None,
                   fechar_editor=True)


def horario(valor):
    return datetime.fromisoformat(valor.replace("Z", "+00:00")).astimezone(FUSO).strftime("%d/%m/%Y às %H:%M")


@st.fragment(run_every=60)
def lista():
    if not tem_acesso_modulo("10"):
        st.rerun()
    try:
        itens = abertas()
    except ErroPRISMA:
        logging.exception("Falha na consulta de pendências")
        st.error("Não foi possível consultar a lista de pendências.")
        if st.button("Tentar novamente"):
            _total.clear()
            st.rerun()
        return
    _mostrar_lista(itens)


def _mostrar_lista(itens, *, em_edicao=False):
    if aviso := st.session_state.pop("m10_mensagem", None):
        st.success(aviso)
    criar = pode_executar_acao("10", "criar")
    editar = pode_executar_acao("10", "editar")
    resumo, nova = st.columns([3, 1], vertical_alignment="center")
    resumo.subheader("1 pendência em aberto" if len(itens) == 1 else f"{len(itens)} pendências em aberto")
    if not em_edicao and nova.button("Nova pendência", icon=":material/add:", type="primary", width="stretch", disabled=not criar):
        _abrir_editor(itens)
    if not itens:
        st.info("Nenhuma pendência em aberto.")
        return
    estilo_registros()
    for item in itens:
        chave = f"m10_{item['id']}_{item['versao']}"
        with st.container(border=True):
            confirmar = not em_edicao and pode_confirmar(item)
            texto, botoes = st.columns([3, 2.2 if confirmar else 1.4], vertical_alignment="center")
            with texto:
                st.html(registro_html(item))
            with botoes, st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                if not em_edicao and st.button("Editar", icon=":material/edit:", key=chave+"_editar", disabled=not editar):
                    _abrir_editor(itens, item)
                if confirmar and st.button("Visualizado", icon=":material/visibility:", key=chave+"_visto",
                                            disabled=not editar):
                    gravar("Leitura confirmada. A pendência continua aberta.", item, visualizar=True)
                if not em_edicao and st.button("Atendido", icon=":material/check_circle:", key=chave+"_atender",
                             disabled=not editar):
                    gravar("Pendência atendida e retirada da lista.", item, atender=True)


def estilo_registros():
    st.html("""
    <style>
    .m10-registro {line-height:1.35; overflow-wrap:anywhere;}
    .m10-registro .titulo {font-size:15px; font-weight:600;}
    .m10-registro .descricao {font-size:13px; white-space:pre-wrap; margin-top:2px;}
    .m10-registro .datas {font-size:12px; opacity:.75; margin-top:3px;}
    </style>
    """)


def registro_html(item):
    datas = f"Criada por <strong>{escape(nome(item, 'criador'))}</strong> · {horario(item['criado_em'])}"
    if item.get("direcionado_a"):
        datas += f" · Direcionado a <strong>{escape(nome(item, 'destinatario'))}</strong>"
        if item.get("visualizado_em"):
            datas += " · <strong>✓ Visualizado</strong> em " + horario(item["visualizado_em"])
        elif not item.get("atendido_em"):
            datas += " · Aguardando visualização"
    if item.get("atendido_em"):
        datas += f"<br>Atendida por <strong>{escape(nome(item, 'atendente'))}</strong> · {horario(item['atendido_em'])}"
        if item.get("reaberto_em"):
            datas += " · Reaberta em " + horario(item["reaberto_em"])
    elif item["versao"] > 1:
        datas += " · Atualizada em " + horario(item["atualizado_em"])
    descricao = escape(item["descricao"])
    detalhe = f'<div class="descricao">{descricao}</div>' if descricao else ""
    return (
        '<div class="m10-registro">'
        f'<div class="titulo">{escape(item["titulo"])}</div>'
        f'{detalhe}<div class="datas">{datas}</div></div>'
    )


def _retomar(prazo):
    pausa = st.session_state.get("m10_pausa", {})
    if pausa.get("retomar") == prazo and monotonic() >= prazo:
        st.session_state.pop("m10_pausa", None)
        st.rerun()


def _painel():
    pausa = st.session_state.get("m10_pausa")
    if pausa and pausa["usuario"] == st.session_state["prisma_usuario_id"]:
        if "abrir" in pausa:
            item = pausa.pop("abrir")
            _mostrar_lista(pausa["itens"], em_edicao=True)
            formulario(item)
            return
        prazo = pausa.get("retomar", 0)
        restante = prazo - monotonic()
        if restante > 0:
            # Temporizador transitório, descartado ao remontar a lista de 60 s.
            st.fragment(run_every=max(restante, 0.1))(_retomar)(prazo)
            st.caption("Atualização da lista em instantes…")
            _mostrar_lista(pausa["itens"])
            return
    st.session_state.pop("m10_pausa", None)
    lista()


def exibir():
    if st.sidebar.button("Voltar ao Menu Principal", icon=":material/arrow_back:", width="stretch"):
        st.switch_page("app.py")
    if st.sidebar.button("Atualizar lista", icon=":material/refresh:", width="stretch"):
        _total.clear()
        st.session_state.pop("m10_pausa", None)
        st.rerun()
    if st.sidebar.button("Histórico", icon=":material/history:", width="stretch"):
        _historico.clear()
        historico()
    st.caption("PRISMA COI   /   MÓDULO 10")
    st.title("Pendências")
    st.caption("Lista compartilhada · Mais antigas primeiro · Ao marcar Atendido, a pendência sai da lista.")
    _painel()
