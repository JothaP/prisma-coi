"""Cadastro único para Farol, Relatórios Integrados e Consulta Operacional."""
import hashlib
import re
from collections import Counter

import pandas as pd
import streamlit as st

from equipamentos_dados import (CAMPOS, codigo, comparar, exportar, ler, localizavel,
                                 normalizar, problema, tabela)
from prisma_backend import ErroPRISMA, _tabela


@st.cache_data(ttl=60, max_entries=2, show_spinner=False)
def _base(tipo):
    try:
        dados = _tabela("rpc/prisma_ler_equipamentos", method="POST", payload={"p_tipo": tipo})
    except ErroPRISMA as exc:
        raise ValueError(f"Cadastro de {tipo} indisponível no Supabase.") from exc
    if not isinstance(dados, dict) or not isinstance(dados.get("itens"), list):
        raise ValueError("Resposta inválida ao consultar o cadastro.")
    return dados


def carregar(tipo):
    return tabela(tipo, [r for r in _base(tipo)["itens"] if r.get("operacional", True) and localizavel(r)])


def _pode(acao):
    from auth import pode_executar_acao
    return pode_executar_acao("5", acao)


def _salvar(tipo, versao, acao, itens, excluir=None):
    from auth import registrar_atividade
    if not _pode(acao):
        st.error("Sem permissão para esta operação.")
        return
    try:
        resposta = _tabela("rpc/prisma_gravar_equipamentos", method="POST", payload={
            "p_tipo": tipo, "p_versao": versao, "p_autor": st.session_state["prisma_usuario_id"],
            "p_itens": itens, "p_excluir": excluir,
        })
    except ErroPRISMA:
        _base.clear()
        st.error("Não foi possível confirmar a gravação. Recarregue o cadastro antes de tentar novamente.")
        return
    _base.clear()
    if resposta.get("conflito"):
        st.session_state["equip_aviso"] = ("warning", "A base mudou. Confira os dados e refaça a operação.")
    else:
        total = len(itens) or 1
        mensagem = "Cadastro excluído." if excluir else f"Registros salvos com sucesso — {total}."
        st.session_state["equip_aviso"] = ("success", mensagem)
        try:
            registrar_atividade("5", "gravar" if acao == "importar" else acao,
                                registro_id=excluir or itens[0].get("id"),
                                detalhes=f"{acao} · {tipo} · {total} registro(s)")
        except ErroPRISMA:
            st.session_state["equip_aviso"] = ("warning", mensagem + " Falha ao registrar a auditoria.")
    st.rerun()


@st.cache_data(max_entries=4, show_spinner=False)
def _planilha(tipo, versao, _itens):
    return exportar(tipo, _itens)


def _chave_matricula(item):
    valor = (item.get("matricula") or "").strip().casefold()
    # Preserva zeros à esquerda e o texto original armazenado.
    return re.sub(r"[.\s/-]", "", valor) if re.fullmatch(r"[0-9.\s/-]+", valor) else valor


def _duplicidades(base, itens):
    """Verifica o estado final do lote, inclusive trocas entre dois ativos."""
    anteriores = {r["id"]: r for r in base}
    alterados = {r["id"] for r in itens if r.get("id")}
    grupos = {}
    for r in itens:
        chave = _chave_matricula(r)
        if chave and chave != _chave_matricula(anteriores.get(r.get("id"), {})):
            grupos.setdefault(chave, [])
    if not grupos:
        return {}
    for r in base:
        if r["id"] not in alterados and (chave := _chave_matricula(r)) in grupos:
            grupos[chave].append(r)
    for r in itens:
        chave = _chave_matricula(r)
        if chave in grupos:
            grupos[chave].append(r)
    return {k: registros for k, registros in grupos.items() if len(registros) > 1}


def _confirmar_matriculas(base, itens, chave):
    duplicadas = _duplicidades(base, itens)
    if not duplicadas:
        return True
    st.warning("Matrícula repetida. Confira os ativos abaixo. Se houver erro, corrija a matrícula antes de salvar.")
    linhas = [{"Matrícula": r["matricula"], "Código": r["codigo"],
               "Nome do ativo": r["detalhe"], "Município": r["municipio"]}
              for grupo in duplicadas.values() for r in grupo]
    st.dataframe(pd.DataFrame(linhas), hide_index=True, use_container_width=True)
    assinatura = hashlib.sha256(repr(linhas).encode()).hexdigest()
    return st.checkbox("Confirmo que os ativos indicados compartilham a matrícula de forma intencional",
                       key=f"confirmar_matricula_{chave}_{assinatura}")


def _importar(tipo, versao, base):
    arquivo = st.file_uploader("Enviar CSV ou Excel", type=["csv", "xlsx", "xls"],
                               key=f"arquivo_{tipo}_{versao}")
    if tipo == "loggers":
        st.caption("Envie a exportação original do Galaxia. O sistema usa Galaxia ID, Nome, Endereço, Localidade, Latitude e Longitude para cadastrar os medidores de pressão.")
        st.caption("Use a exportação completa. Somente loggers de pressão com estado 1 - Instalado entram em uso, mesmo desconectados.")
    else:
        st.caption("A matrícula é opcional. Deixe em branco para manter o valor atual. Para apagar, edite o poço individualmente. Use texto no Excel para preservar zeros à esquerda.")
    st.caption("Para arquivos no formato PRISMA, use a planilha exportada como modelo. Mantenha CHAVE_CADASTRO para editar e deixe em branco para novos códigos. Sem chave, a comparação usa o código do equipamento.")
    if arquivo is None:
        return
    conteudo = arquivo.getvalue()
    try:
        resumo = {}
        entrada = ler(tipo, arquivo.name, conteudo, resumo=resumo)
        if resumo:
            st.info(f"Galaxia · {resumo['total']} linhas lidas · {len(entrada)} com pressão e estado instalado · {resumo['ignorados']} ignoradas.")
    except ValueError as exc:
        st.error(str(exc))
        return
    except Exception:
        st.error("Arquivo inválido. Confira o formato e o separador das colunas.")
        return
    gravar, previa, ausentes = comparar(base, entrada)
    contagem = Counter(r["Situação"] for r in previa)
    for coluna, rotulo, valor in zip(st.columns(5),
            ["Novos", "Atualizados", "Inalterados", "Ausentes", "Revisar"],
            [contagem["Novo"], contagem["Atualizado"], contagem["Inalterado"], len(ausentes), contagem["Revisar"]]):
        coluna.metric(rotulo, valor)
    suspender = [r for r in ausentes if resumo and r.get("operacional", True)]
    if resumo:
        st.caption("Ausentes da lista de instalados permanecem no cadastro do Módulo 5, fora dos mapas e relatórios.")
    else:
        st.caption("Os ausentes serão mantidos. Somente registros novos ou alterados serão gravados.")
    ordem = {"Revisar": 0, "Atualizado": 1, "Novo": 2, "Inalterado": 3}
    st.dataframe(pd.DataFrame(sorted(previa, key=lambda r: ordem[r["Situação"]])),
                 hide_index=True, use_container_width=True)
    if ausentes:
        with st.expander("Ausentes da lista de instalados" if resumo else "Ausentes do arquivo"):
            st.dataframe(tabela(tipo, ausentes), hide_index=True, use_container_width=True)
    if suspender:
        st.warning(f"{len(suspender)} cadastro(s) sairão do uso operacional. A próxima exportação que indicar instalação poderá reativá-los.")
        gravar.extend({"id": r["id"], "operacional": False} for r in suspender)
    if any(r["id"] is None for r in gravar) and not _pode("criar"):
        st.warning("Importação bloqueada. A planilha contém novos registros e seu perfil não pode criar cadastros.")
        return
    if any(r["id"] for r in gravar) and not _pode("editar"):
        st.warning("Importação bloqueada. Seu perfil não pode editar os registros existentes.")
        return
    digest = hashlib.sha256(conteudo).hexdigest()
    if contagem["Revisar"]:
        st.warning("Corrija os registros marcados como Revisar antes de importar.")
        return
    if suspender and not st.checkbox("Confirmo que a exportação do Galaxia está completa", key=f"completa_{versao}_{digest}"):
        return
    if tipo == "loggers" and not resumo and any(not r["id"] for r in gravar):
        if not st.checkbox("Confirmo que os novos loggers estão instalados", key=f"instalados_{versao}_{digest}"):
            return
    if gravar:
        if tipo == "pocos" and not _confirmar_matriculas(base, gravar, f"importar_{versao}_{digest}"):
            return
        if st.button(f"Confirmar importação de {len(gravar)} registro(s)", type="primary",
                     key=f"aplicar_{tipo}_{versao}_{digest}"):
            _salvar(tipo, versao, "importar", gravar)


def _formulario(tipo, versao, base, atual=None):
    dados = atual or dict.fromkeys(CAMPOS, "")
    acao = "editar" if atual else "criar"
    chave = f"{tipo}_{versao}_{dados.get('id', 'novo')}"
    ativo = tipo == "pocos"
    with st.container(border=True) if ativo else st.form("form_" + chave):
        a, b = st.columns(2)
        item = {"codigo": a.text_input("Identificação do ativo", dados["codigo"], key=f"codigo_{chave}"),
                "municipio": b.text_input("Município", dados["municipio"], key=f"municipio_{chave}"),
                "id_origem": dados["id_origem"]}
        if tipo == "pocos":
            item["matricula"] = st.text_input("Matrícula", dados.get("matricula", ""), key=f"matricula_{chave}")
        elif dados["id_origem"]:
            st.text(f"Galaxia ID · {dados['id_origem']}")
        item["detalhe"] = st.text_input("Nome do poço", dados["detalhe"], key=f"nome_{chave}") if tipo == "pocos" else st.text_area("Endereço", dados["detalhe"])
        a, b = st.columns(2)
        item["latitude"] = a.text_input("Latitude", dados["latitude"], key=f"lat_{chave}")
        item["longitude"] = b.text_input("Longitude", dados["longitude"], key=f"lon_{chave}")
        instalado = tipo != "loggers" or atual is not None or st.checkbox("Confirmo que o logger está instalado")
        confirmado = True
        if ativo:
            confirmado = _confirmar_matriculas(base, [dict(item, id=dados.get("id"))], chave)
            salvar = st.button("Salvar cadastro", type="primary", key=f"salvar_{chave}", disabled=not confirmado)
        else:
            salvar = st.form_submit_button("Salvar cadastro", type="primary")
        if salvar and confirmado:
            if not instalado:
                st.warning("Confirme a instalação antes de cadastrar o logger.")
                return
            novo = normalizar(item)
            if problema(novo):
                st.error(problema(novo))
            elif atual and novo == normalizar(atual):
                st.info("Nenhuma alteração.")
            elif codigo(novo) != codigo(dados) and any(codigo(r) == codigo(novo) for r in base):
                st.error("Código já cadastrado. Selecione o registro para editar.")
            else:
                _salvar(tipo, versao, acao, [dict(novo, id=dados.get("id"))])


def exibir():
    tipo = st.radio("Base", ["pocos", "loggers"], horizontal=True,
                    format_func={"pocos": "Poços / Ativos", "loggers": "Loggers"}.get)
    if "equip_aviso" in st.session_state:
        nivel, mensagem = st.session_state.pop("equip_aviso")
        getattr(st, nivel)(mensagem)
    try:
        snapshot = _base(tipo)
    except ValueError as erro:
        st.error(str(erro))
        return
    base, versao = snapshot["itens"], snapshot["versao"]
    opcoes = ["Consultar"]
    if _pode("criar"):
        opcoes.append("Novo cadastro")
    if _pode("importar"):
        opcoes.append("Importar")
    a, b = st.columns([3, 1])
    modo = a.radio("Ação", opcoes, horizontal=True, label_visibility="collapsed")
    if _pode("exportar"):
        b.download_button("Baixar base atual", _planilha(tipo, versao, base),
                          file_name=tipo + ".xlsx", on_click="ignore")
    if modo == "Importar":
        _importar(tipo, versao, base)
        return
    if modo == "Novo cadastro":
        _formulario(tipo, versao, base)
        return
    rotulo = "Pesquisar por matrícula, código, município ou nome" if tipo == "pocos" else "Pesquisar por Galaxia ID, código, município ou endereço"
    termo = st.text_input(rotulo, key=f"busca_{tipo}").strip().casefold()
    revisar = st.checkbox("Mostrar somente cadastros incompletos ou com coordenadas inválidas")
    linhas = [r for r in base if (not revisar or problema(r)) and
              termo in " ".join(r.get(c, "") for c in ("codigo", "municipio", "detalhe", "matricula", "id_origem")).casefold()]
    st.caption(f"{len(linhas)} de {len(base)} registros · Selecione uma linha para abrir o cadastro.")
    df = tabela(tipo, linhas)
    if tipo == "loggers":
        df.insert(0, "Uso operacional", ["Sim" if r.get("operacional", True) else "Não" for r in linhas])
    df["Observação"] = [problema(r) for r in linhas]
    filtro = hashlib.sha256(termo.encode()).hexdigest()
    evento = st.dataframe(df, hide_index=True, use_container_width=True, on_select="rerun",
                          selection_mode="single-row", key=f"grade_{tipo}_{versao}_{revisar}_{filtro}")
    if evento.selection.rows:
        atual = linhas[evento.selection.rows[0]]
        st.subheader(f"{atual['codigo']} · {atual['municipio']}")
        if _pode("editar"):
            _formulario(tipo, versao, base, atual)
        if _pode("excluir"):
            with st.popover("Excluir cadastro"):
                st.write("Confirma a exclusão deste equipamento da base compartilhada?")
                st.text(f"{atual['codigo']} · {atual['detalhe']} · {atual['latitude']} / {atual['longitude']}")
                if st.button("Confirmar exclusão", key=f"excluir_{atual['id']}_{versao}"):
                    _salvar(tipo, versao, "excluir", [], atual["id"])
