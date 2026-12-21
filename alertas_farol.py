"""Avisos de novas concentrações, publicados pelo Farol após gravar as O.S."""
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import logging
import re
from time import time
from zoneinfo import ZoneInfo

import streamlit as st
from prisma_backend import _tabela

TABELA = "prisma_alertas_farol"
FUSO = ZoneInfo("America/Fortaleza")


def localidade(bloco, unidade):
    campo = "Cidade" if unidade == "API" else "Bairro"
    nomes = []
    for valor in bloco[campo].fillna(""):
        nome = " ".join(str(valor).split())
        if campo == "Bairro":
            nome = re.sub(r"^bairro\s*[-:–]?\s+", "", nome, flags=re.I)
        if nome:
            nomes.append(nome.title())
    if not nomes:
        return "Cidade não informada" if unidade == "API" else "Bairro não informado"
    contagens = Counter(nomes)
    nome = min(contagens, key=lambda x: (-contagens[x], x))
    return " ".join(p.lower() if p in {"Do","Da","Dos","Das","De","E"} else
                    p.upper() if re.fullmatch(r"[IVX]+", p) else p for p in nome.split())


def grupos(concentracoes, pontos, chave_ponto):
    if concentracoes.empty:
        return []
    codigos = dict(zip(concentracoes["GRUPO"], concentracoes["ID_CONCENTRACAO"]))
    resultado = []
    for grupo, bloco in pontos.groupby("_grupo", sort=False):
        codigo = str(codigos[grupo])
        unidade = codigo.split()[0]
        # O código C001 pode mudar. Guardar referências às O.S., sem números em claro.
        ordens = {sha256(chave_ponto(r).encode()).hexdigest() for r in bloco.to_dict("records")}
        resultado.append((codigo, unidade, ordens, localidade(bloco, unidade)))
    return resultado


def novidades(antes, depois, dia):
    # Cada grupo anterior pode continuar em um único grupo atual. Nas divisões,
    # conservar o ramo com mais O.S. em comum. Fusões não geram novos avisos.
    origem = {(unidade, os): i for i, (_, unidade, ordens, _) in enumerate(antes) for os in ordens}
    pares = Counter((origem[unidade, os], j)
                    for j, (_, unidade, ordens, _) in enumerate(depois)
                    for os in ordens if (unidade, os) in origem)
    usados, continuacoes = set(), set()
    for i, j in sorted(pares, key=lambda par: (-pares[par], par)):
        if i not in usados and j not in continuacoes:
            usados.add(i)
            continuacoes.add(j)
    novos = []
    for j, (_, unidade, ordens, nome) in enumerate(depois):
        if j in continuacoes:
            continue
        assinatura = "|".join([dia.isoformat(), unidade, *sorted(ordens)])
        novos.append(dict(id=sha256(assinatura.encode()).hexdigest(), dia=dia.isoformat(),
                          unidade=unidade, ordens=sorted(ordens), localidade=nome))
    return novos


def publicar(novos):
    if novos:
        _tabela(TABELA, method="POST", params={"on_conflict": "id"}, payload=novos,
                prefer="resolution=ignore-duplicates,return=minimal")
        _recentes.clear()


@st.cache_data(ttl=12, max_entries=2, show_spinner=False)
def _recentes(dia):
    inicio = datetime.combine(dia - timedelta(days=1), datetime.min.time(), tzinfo=FUSO)
    itens = []
    while True:
        lote = _tabela(TABELA, params={"publicado_em": "gte." + inicio.isoformat(),
                       "order": "publicado_em.asc,id.asc", "limit": 500, "offset": len(itens)})
        itens.extend(lote)
        if len(lote) < 500:
            return itens


def receber(agora):
    estado = st.session_state.setdefault("m3_avisos", {"inicio": agora, "vistos": set(), "fila": {}})
    fila = estado["fila"]
    try:
        for aviso in _recentes(datetime.fromtimestamp(agora, FUSO).date()):
            chave = aviso["id"]
            if chave in estado["vistos"]:
                continue
            publicado = datetime.fromisoformat(aviso["publicado_em"].replace("Z", "+00:00"))
            if publicado.timestamp() < estado["inicio"]:
                continue
            estado["vistos"].add(chave)
            fila[chave] = dict(aviso, recebido=time())
        return fila, False
    except Exception:
        logging.exception("Consulta de avisos do Farol indisponível")
        return fila, True


def botao(aviso, fila, prefixo):
    rotulo = f"{aviso['unidade']} - {aviso['localidade']}"
    if st.button(rotulo, key=prefixo + aviso["id"], width="stretch"):
        st.session_state["m3_destino"] = fila.pop(aviso["id"])
        st.switch_page("pages/3_Farol_Operacional.py")


def localizar(aviso, atuais):
    ordens = set(aviso["ordens"])
    opcoes = [(len(ordens & membros), codigo) for codigo, unidade, membros, _ in atuais
              if unidade == aviso["unidade"] and ordens.intersection(membros)]
    opcoes.sort(reverse=True)
    if opcoes and (len(opcoes) == 1 or opcoes[0][0] > opcoes[1][0]):
        return opcoes[0][1]
    return ""


def focar(codigo):
    estado = st.session_state
    for chave in ("farol_v2_os_raio_aberto", "farol_v2_os_selecionada",
                  "farol_m3_pydeck_elemento", "farol_m3_pydeck_ultima_selecao"):
        estado.pop(chave, None)
    for chave in ("farol_v2_concentracao", "farol_concentracao_expandida",
                  "farol_v2_detalhe_aberto", "farol_m3_pydeck_codigo_foco"):
        estado[chave] = codigo
    estado["farol_m3_pydeck_versao_foco"] = estado.get("farol_m3_pydeck_versao_foco", 0) + 1
