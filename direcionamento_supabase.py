"""Persistência compartilhada do Painel de Direcionamento."""
from copy import deepcopy
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import streamlit as st
from auth import pode_executar_acao, tem_acesso_modulo
from prisma_backend import ErroPRISMA, _tabela
from farol_eventos_relatorio_integrado import normalizar_texto

TABELA = "prisma_m9_direcionamento"
SEM = "Sem vínculo no mapa"
CAMPOS = ("Local informado", "Bairro", "Ativo", "Problema", "Equipe", "Status",
          "Direcionamento", "Resolução")
FUSO = ZoneInfo("America/Fortaleza")


def identidade(r):
    campos = ["Bairro", "Ativo"] if r["Ativo"] else ["Bairro","Local informado","Problema","Equipe","Direcionamento"]
    if r["Bairro"] == SEM:
        campos.append("Local informado")
    return tuple(normalizar_texto(r[k]) for k in campos)


def conteudo(r):
    return {k: str(r.get(k) or "").strip() for k in CAMPOS}


def preparar(antes, itens, usuario, nome, hora, base, acao):
    por_id = {r["_id"]:r for r in antes}
    por_chave = {identidade(r):r for r in antes}
    saida, usados, chaves = [], set(), set()
    for item in itens:
        novo = conteudo(item)
        chave = identidade(novo)
        if chave in chaves:
            raise ValueError("Há dois apontamentos iguais. Confira os ativos e os bairros.")
        chaves.add(chave)
        origem = item.get("_id")
        if origem and origem not in por_id:
            raise ValueError("Registro desconhecido. Reabra o painel.")
        antigo = por_id.get(origem) if origem else por_chave.get(chave)
        if antigo and antigo["_id"] in usados:
            raise ValueError("O mesmo registro foi editado duas vezes. Revise as linhas.")
        if antigo:
            usados.add(antigo["_id"])
            if conteudo(antigo)==novo:
                saida.append(antigo)
                continue
        registro = dict(novo, _id=antigo["_id"] if antigo else uuid4().hex,
                        Atualização=hora, Responsável=nome)
        registro["_historico"] = list(antigo["_historico"]) if antigo else []
        mudancas = [k for k in CAMPOS if antigo and antigo.get(k)!=novo[k]]
        evento = dict(autor=nome, usuario=usuario, hora=hora, acao=acao, status=novo["Status"],
                      campos=mudancas)
        if acao=="Migração da sessão" and item.get("Atualização"):
            evento["origem"] = item["Atualização"]
        registro["_historico"].append(evento)
        if novo["Status"]=="Concluído":
            if antigo and antigo["Status"]=="Concluído" and antigo["Bairro"]==novo["Bairro"]:
                registro["_base"] = antigo.get("_base")
            else:
                registro["_base"] = base.get(novo["Bairro"], {"dia":hora[:10]})
                if evento.get("origem") and evento["origem"][:10] != hora[:10]:
                    registro["_base"] = {"dia":evento["origem"][:10]}
        saida.append(registro)
    if set(por_id)-usados and not pode_executar_acao("9","excluir"):
        raise ValueError("Sem permissão para remover apontamentos.")
    return saida


def usuario_atual():
    if not tem_acesso_modulo("9") or not st.session_state.get("prisma_usuario_id"):
        raise ValueError("Acesso ao Painel de Direcionamento indisponível.")
    return str(st.session_state["prisma_usuario_id"])


def ler():
    usuario = usuario_atual()
    linhas = _tabela(TABELA,params={"id":"eq.1","select":"revisao,geracao,municipios"})
    if len(linhas)!=1:
        raise ErroPRISMA("Estado compartilhado indisponível.")
    return dict(linhas[0], usuario=usuario)


def gravar(estado, municipios, limpar=False):
    usuario = usuario_atual()
    if estado["usuario"]!=usuario or not pode_executar_acao("9","excluir" if limpar else "editar"):
        raise ValueError("Sem permissão para esta operação.")
    dados = dict(municipios={} if limpar else municipios, revisao=estado["revisao"]+1,
                 geracao=estado["geracao"]+int(limpar),autor=usuario,
                 atualizado_em=datetime.now(FUSO).isoformat())
    retorno = _tabela(TABELA,method="PATCH",payload=dados,prefer="return=representation",
                      params={"id":"eq.1","revisao":"eq."+str(estado["revisao"]),"select":"revisao"})
    if not retorno:
        raise ValueError("O painel foi alterado em outra sessão. Atualize a leitura e confira antes de salvar novamente.")
    from direcionamento_dados import sinais_compartilhados
    sinais_compartilhados.clear()
    estado.update(revisao=dados["revisao"],geracao=dados["geracao"],municipios=dados["municipios"])


class Pontos(list):
    """Lista municipal vinculada à versão consultada, inclusive dentro do diálogo."""
    def __init__(self, estado, cidade, resumo):
        self.estado = estado
        self.cidade = cidade
        self.base = {n:dict(dia=datetime.now(FUSO).strftime("%d/%m/%Y"), os=int(r["os"]),
                            baixas=int(r["baixas"])) for n,r in (resumo or {}).items()}
        super().__init__(deepcopy(estado["municipios"].get(cidade,[])))

    def aplicar(self, itens, acao):
        usuario = self.estado["usuario"]
        antes = self.estado["municipios"].get(self.cidade,[])
        atual = preparar(antes,itens,usuario,st.session_state.get("usuario_logado") or usuario,
                         datetime.now(FUSO).strftime("%d/%m/%Y %H:%M:%S"),self.base,acao)
        if atual!=antes:
            cidades = dict(self.estado["municipios"])
            if atual:
                cidades[self.cidade]=atual
            else:
                cidades.pop(self.cidade,None)
            gravar(self.estado,cidades)
        self[:] = atual


def migrar_sessao(estado, pendente, selecionado=None, resumo=None):
    """Importa somente dados inéditos do usuário autenticado. Preserva divergências locais."""
    usuario = estado["usuario"]
    legados = st.session_state.get("pd_comunicados",{})
    antigos = st.session_state.get("pd_fichas_"+usuario,{})
    cidades = {c for (u,c),itens in legados.items() if u==usuario and itens} | set(antigos)
    conflitos = []
    if not cidades or not pode_executar_acao("9","editar"):
        return conflitos
    for cidade in sorted(cidades):
        locais = list(legados.get((usuario,cidade),[]))
        for nome,f in antigos.get(cidade,{}).items():
            locais.append({"Bairro":nome,"Local informado":nome,"Ativo":"","Equipe":"",
                "Problema":f["Problema"],"Direcionamento":f["Direcionamento"] or f["Problema"],
                "Status":"Programado" if f["Direcionamento"] else pendente,"Atualização":f["Atualização"]})
        pontos = Pontos(estado,cidade,resumo if cidade==selecionado else None)
        unicos = {identidade(r):r for r in pontos}
        restantes = []
        for r in locais:
            chave = identidade(r)
            if chave in unicos and conteudo(unicos[chave])==conteudo(r):
                continue
            if chave in unicos or estado["geracao"]:
                restantes.append(r)
                conflitos.append(dict(r, Município=cidade))
            else:
                unicos[chave]=r
        if len(unicos)>len(pontos):
            pontos.aplicar(list(unicos.values()),"Migração da sessão")
            st.session_state["pd_aviso"]="Apontamentos desta sessão transferidos para o painel compartilhado."
        legados[usuario,cidade]=restantes
        antigos.pop(cidade,None)
    return conflitos
