"""Painel de Direcionamento · protótipo de acompanhamento por bairro."""
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import math
import sys

import pandas as pd
import pydeck as pdk
import streamlit as st

raiz = str(Path(__file__).resolve().parent.parent)
if raiz not in sys.path:
    sys.path.insert(0, raiz)
from auth import exigir_acesso_modulo, tem_acesso_modulo
from farol_eventos_relatorio_integrado import bairros_do_farol

st.set_page_config(page_title="Painel de Direcionamento | PRISMA", page_icon="🧭", layout="wide")
exigir_acesso_modulo("teste")

import hashlib
import json
from functools import lru_cache
from farol_eventos_relatorio_integrado import (
    limpar_nome_bairro, nomes_reconhecidos_feicao, normalizar_municipio,
    normalizar_texto, normalizar_cabecalho, ponto_em_bairro, parse_float,
)

PASTEL = [255, 169, 139, 172]
CABECALHO_PONTOS = [
    "Nº da O.S",
    "Matrícula",
    "Cidade",
    "Bairro",
    "Latitude",
    "Longitude",
    "Status OS",
    "Dt. Emissão",
    "Serviço Executado",
    "Endereço",
]


def chave_os(reg):
    numero = normalizar_texto(reg.get("Nº da O.S"))
    if numero:
        return "OS:" + numero
    base = "|".join(normalizar_texto(reg.get(c, "")) for c in CABECALHO_PONTOS)
    return "HASH:" + hashlib.sha1(base.encode()).hexdigest()


def quadro(valores, colunas):
    if not valores:
        raise ValueError("Base sem cabeçalho")
    aliases = {normalizar_cabecalho(c): c for c in colunas}
    aliases.update({"LAT":"Latitude", "LON":"Longitude", "LONG":"Longitude",
                    "PRESSAO":"Pressao_MCA", "MCA":"Pressao_MCA"})
    cab = [aliases.get(normalizar_cabecalho(c)) for c in valores[0]]
    if not set(colunas[:3]).issubset(cab):
        raise ValueError("Campos obrigatórios ausentes")
    return pd.DataFrame.from_records(
        [{k:v for k,v in zip(cab, linha) if k} for linha in valores[1:] if any(linha)],
        columns=colunas).fillna("")


@st.cache_resource(ttl=300, show_spinner=False)
def cliente_leitura():
    import gspread
    from google.oauth2.service_account import Credentials

    conf = st.secrets["gcp_json"]
    cliente = gspread.authorize(Credentials.from_service_account_info(
        json.loads(conf) if isinstance(conf, str) else dict(conf),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]))
    return cliente


def planilha_farol():
    return cliente_leitura().open_by_key(st.secrets["farol_producao_spreadsheet_id"])


@st.cache_data(ttl=60, max_entries=2, show_spinner=False)
def pedidos_farol():
    import gspread
    from farol_coordenadas_os import NOME_ABA, interpretar_historico, aplicar_correcoes
    farol = planilha_farol()
    pedidos = quadro(farol.worksheet("PONTOS").get_all_values(),
                     ["Cidade", "Bairro", "Dt. Emissão"] +
                     [c for c in CABECALHO_PONTOS if c not in ("Cidade", "Bairro", "Dt. Emissão")])
    try:
        correcoes = interpretar_historico(farol.worksheet(NOME_ABA).get_all_values())
    except gspread.WorksheetNotFound:
        correcoes = {}
    return aplicar_correcoes(pedidos, correcoes, chave_os)


@st.cache_data(ttl=60, max_entries=2, show_spinner=False)
def medidas_pressao():
    from historico_pressao_supabase import combinar_modulo1
    cliente = cliente_leitura()
    planilha = cliente.open_by_key("15iN3YEGyxk3l1ZKaHJJp-BvTfVHqpd7gL1GX3RbAKUU")
    valores, _ = combinar_modulo1(planilha.worksheet("baixa_pressao").get_all_values())
    medidas = quadro(valores, ["Municipio", "Data", "Pressao_MCA", "Bairro", "Latitude", "Longitude", "ID"])
    return medidas, datetime.now(ZoneInfo("America/Fortaleza"))


@lru_cache(maxsize=8192)
def dia_base(valor):
    texto = str(valor).strip()
    if not texto:
        return None
    numero = parse_float(texto)
    if numero is not None and 20000 <= numero <= 90000:
        return (pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(numero))).date()
    data = pd.to_datetime(texto, dayfirst=not (len(texto) >= 5 and texto[:4].isdigit()),
                          errors="coerce")
    return None if pd.isna(data) else data.date()


def localizador(feicoes, municipio):
    diretos, aliases, zonas = {}, {}, []
    for item in feicoes:
        if item.get("municipio") != municipio:
            continue
        nome = str(item.get("nome") or "").strip()
        if not nome:
            continue
        diretos[limpar_nome_bairro(nome)] = nome
        for alias in nomes_reconhecidos_feicao(item):
            aliases.setdefault(alias, set()).add(nome)
        for parte in item.get("aneis_por_poligono") or [[p] for p in item["poligonos"]]:
            if not parte or len(parte[0]) < 3:
                continue
            p = parte[0]
            area = abs(sum(x*b-y*a for (x,y),(a,b) in zip(p, p[1:]+p[:1])))
            ys, xs = zip(*p)
            zonas.append((area, min(ys), max(ys), min(xs), max(xs), nome, {"aneis_por_poligono":[parte]}))
    zonas.sort(key=lambda z: z[0])

    def localizar(reg):
        lat, lon = parse_float(reg["Latitude"]), parse_float(reg["Longitude"])
        if lat and lon:
            for _, sul, norte, oeste, leste, nome, forma in zonas:
                if sul <= lat <= norte and oeste <= lon <= leste and ponto_em_bairro(lat, lon, forma):
                    return nome
        chave = limpar_nome_bairro(reg["Bairro"])
        opcoes = aliases.get(chave, set())
        return diretos.get(chave) or (next(iter(opcoes)) if len(opcoes)==1 else None)
    return localizar


@st.cache_data(ttl=60, max_entries=16, show_spinner=False)
def cruzar(_pedidos, _medidas, _feicoes, municipio, nomes, inicio, fim, versao):
    pedidos, medidas, feicoes = _pedidos, _medidas, _feicoes
    localizar = localizador(feicoes, municipio)
    resumo = {n: {"protocolos":set(), "os":0, "baixas":0, "minima":None} for n in nomes}
    sem_area = [0, 0]
    for i, (base, cidade, data) in enumerate(((pedidos,"Cidade","Dt. Emissão"), (medidas,"Municipio","Data"))):
        recorte = base.loc[base[cidade].map(normalizar_municipio) == municipio]
        vistos = set()
        for reg in recorte.to_dict("records"):
            dia = dia_base(reg[data])
            if dia is None or not inicio <= dia <= fim:
                continue
            if i:
                pressao = parse_float(str(reg["Pressao_MCA"]).lower().removesuffix("mca").strip())
                if pressao is None or not 0 <= pressao < 10:
                    continue
            else:
                chave = chave_os(reg)
                if chave in vistos:
                    continue
            nome = localizar(reg)
            if nome not in resumo:
                sem_area[i] += 1
                continue
            r = resumo[nome]
            if i:
                r["baixas"] += 1
                r["minima"] = pressao if r["minima"] is None else min(r["minima"], pressao)
            else:
                vistos.add(chave)
                r["os"] += 1
                if chave.startswith("OS:"):
                    r["protocolos"].add(chave[3:])
    return resumo, sem_area


@st.cache_data(ttl=45, max_entries=2, show_spinner=False)
def notas_concentracoes():
    import gspread
    try:
        aba = planilha_farol().worksheet("OBS_CONCENTRACOES")
    except gspread.WorksheetNotFound:
        return []
    return aba.get_all_records(numericise_ignore=["all"])


def ids_do_bairro(vinculos, bairro, municipio, protocolos, hoje):
    ids = set()
    for vinculo in vinculos:
        if normalizar_municipio(vinculo.get("municipio")) != municipio:
            continue
        origem = {normalizar_texto(n) for n in str(vinculo.get("os_origem") or "").split(";") if n.strip()}
        # O identificador visual C001 pode ser reutilizado. Priorizar as O.S. do dia.
        if origem:
            if not origem.intersection(protocolos):
                continue
        else:
            nomes = {limpar_nome_bairro(n) for n in re.split(r"[,;]", str(vinculo.get("bairros") or ""))}
            if dia_base(vinculo.get("criado_em")) != hoje or limpar_nome_bairro(bairro) not in nomes:
                continue
        if vinculo.get("evento_id"):
            ids.add(str(vinculo["evento_id"]))
    return sorted(ids)


@st.cache_data(ttl=45, max_entries=128, show_spinner=False)
def movimentos_ficha(eid):
    from integracao_acompanhamento_producao import historico_evento
    return historico_evento(eid)


def observacoes_bairro(feicoes, bairro, municipio, protocolos, hoje):
    import logging
    notas, avisos = [], []
    def adicionar(origem, data, texto):
        texto = str(texto or "").strip()
        if texto and texto.lower() not in {"nan","none","null"}:
            nota = (origem, str(data or "").strip(), texto)
            if nota not in notas:
                notas.append(nota)

    try:
        from integracao_acompanhamento_producao import listar_vinculos, dados_acompanhamento
        ids = ids_do_bairro(listar_vinculos(), bairro, municipio, protocolos, hoje)
        fichas = dados_acompanhamento() if ids else {}
        for eid in ids:
            ficha = fichas.get(eid)
            if not ficha:
                avisos.append("Uma ficha vinculada não está disponível.")
                continue
            titulo = str(ficha.get("titulo") or "Ficha " + eid)
            observacao = ficha.get("observacao") or ficha.get("OBSERVACAO") or ficha.get("Observação")
            if observacao and observacao != ficha.get("descricao"):
                adicionar(titulo + " · Observação", ficha.get("ultima_atualizacao"), observacao)
            adicionar(titulo + " · Relato", ficha.get("ultima_atualizacao"), ficha.get("descricao"))
            try:
                for mov in movimentos_ficha(eid):
                    texto = str(mov.get("descricao") or "").strip()
                    if texto.startswith(("Registro inicial criado. Relato:", "Ficha atualizada:",
                                         "Ficha revisada, sem alteração", "Status atualizado para:")):
                        continue
                    if texto == "Acompanhamento concluído.":
                        continue
                    adicionar(titulo + " · Movimentação", mov.get("data_hora"), texto)
            except Exception:
                logging.exception("Falha nas movimentações do Farol")
                avisos.append("Algumas movimentações estão indisponíveis.")
    except Exception:
        logging.exception("Falha na consulta de fichas do Farol")
        avisos.append("Não foi possível consultar as fichas do Farol.")
    try:
        localizar = None
        for nota in notas_concentracoes():
            if (normalizar_municipio(nota.get("MUNICIPIO")) != municipio
                    or dia_base(nota.get("ATUALIZADO_EM")) != hoje):
                continue
            if localizar is None:
                localizar = localizador(feicoes, municipio)
            if localizar({"Latitude":nota.get("LATITUDE"), "Longitude":nota.get("LONGITUDE"), "Bairro":""}) == bairro:
                adicionar("Observação da concentração", nota["ATUALIZADO_EM"], nota.get("OBSERVACAO"))
    except Exception:
        logging.exception("Falha nas observações de concentrações")
        avisos.append("Não foi possível consultar as observações das concentrações.")
    return notas, avisos


def geometria_visual(linha, linhas, sinalizados):
    # Quando o bairro maior está pintado, deixar a subárea com sua própria situação.
    aneis = linha["poligono"]
    if linha["bairro"] not in sinalizados:
        return {"type":"Polygon", "coordinates":aneis}
    from shapely.geometry import Polygon, mapping
    pol = Polygon(aneis[0], aneis[1:])
    if not pol.is_valid:
        pol = pol.buffer(0)
    area = pol.area
    oeste, sul, leste, norte = pol.bounds
    for outra in linhas:
        if outra["bairro"] == linha["bairro"]:
            continue
        p = outra["poligono"]
        if not any(oeste <= x <= leste and sul <= y <= norte for x,y in p[0]):
            continue
        sub = Polygon(p[0], p[1:])
        if not sub.is_valid:
            sub = sub.buffer(0)
        if 0 < sub.area < area and pol.intersects(sub) and pol.intersection(sub).area > .5 * sub.area:
            pol = pol.difference(sub)
    return mapping(pol)


CORES = {
    "Sem registro": [100, 116, 139, 0],
}


def preparar_mapa(feicoes, municipio):
    linhas = []
    for item in feicoes:
        if item.get("municipio") != municipio:
            continue
        nome = str(item.get("nome") or "").strip()
        origem = item.get("aneis_mapa") or item.get("aneis_por_poligono") or [
            [p] for p in item.get("poligonos", [])
        ]
        for parte in origem:
            if not nome or not parte or len(parte[0]) < 3:
                continue
            aneis = [[[lon, lat] for lat, lon in anel] for anel in parte if len(anel) >= 3]
            linhas.append({"bairro": nome, "poligono": aneis})
    # O PyDeck prioriza a última feição desenhada. Subáreas ficam sobre os bairros.
    def area_externa(linha):
        anel = linha["poligono"][0]
        return abs(sum(x * b - y * a for (x, y), (a, b) in zip(anel, anel[1:] + anel[:1])))

    return sorted(linhas, key=area_externa, reverse=True)


def enquadramento(linhas):
    pontos = [p for linha in linhas for p in linha["poligono"][0]]
    xs, ys = zip(*pontos)
    lat = (min(ys) + max(ys)) / 2
    largura = max(max(xs) - min(xs), .001)
    altura = max(max(ys) - min(ys), .001) / max(.1, math.cos(math.radians(lat)))
    zoom = min(16, math.log2(360 / 512 * min(620 / largura, 435 / altura)))
    return pdk.ViewState(latitude=lat, longitude=(min(xs)+max(xs))/2, zoom=zoom, pitch=0)


def selecionar_mapa(chave, campo, nomes, equipes=()):
    selecao = st.session_state[chave]["selection"]
    clicados = selecao.get("objects", {}).get("equipes", [])
    if clicados and clicados[-1].get("bairro") in nomes:
        st.session_state[campo] = clicados[-1]["bairro"]
        return
    ids = selecao.get("indices", {}).get("equipes", [])
    if ids and 0 <= ids[-1] < len(equipes):
        st.session_state[campo] = equipes[ids[-1]]
        return
    objetos = selecao.get("objects", {}).get("bairros", [])
    if objetos:
        objeto = objetos[-1]
        nome = objeto.get("bairro") or objeto.get("properties", {}).get("bairro")
        if nome in nomes:
            st.session_state[campo] = nome
            return
    indices = selecao.get("indices", {}).get("bairros", [])
    if indices and 0 <= indices[-1] < len(nomes):
        st.session_state[campo] = nomes[indices[-1]]


def selecionar_bairro_painel(campo, nome):
    st.session_state[campo] = nome


def listar_pontos(resumo, sinalizados, estados, campo):
    with st.expander("Reclamação e baixa pressão", expanded=False):
        if not sinalizados:
            st.caption("Nenhum bairro reuniu os dois critérios hoje.")
            return
        for nome in sorted(sinalizados):
            item = resumo[nome]
            minima = f"{item['minima']:.2f}".replace(".", ",")
            with st.container(border=True):
                area, acao = st.columns([4, 1], vertical_alignment="center")
                area.markdown(f"**{nome}** · {estados[nome]}")
                area.caption(f"Reclamações: {item['os']} · Medições abaixo de 10 mca: {item['baixas']} · Mínima: {minima} mca")
                acao.button("Ver no mapa", key=f"pd_ver_{campo}_{nome}", width="stretch",
                            on_click=selecionar_bairro_painel, args=(campo, nome))


import re

PENDENTE = "Pendente de direcionamento"
FASES = [PENDENTE, "Programado", "Em rota", "Em execução", "Aguardando resultado", "Em recuperação", "Concluído"]
ICONES = {
    "EMEC": ("#ffbd38","#ca5504","#813005","M14 2 4 14h7l-1 8 10-12h-7Z"),
    "Serviços": ("#65c4ff","#1664cd","#123978","M21 5a6 6 0 0 1-7 8L6 21a2.2 2.2 0 0 1-3-3l8-8a6 6 0 0 1 8-7l-4 4 2 2Z"),
    "Manobra": ("#48e1c3","#008579","#044b4e","M3 10 12 15 3 20Zm18 0-9 5 9 5ZM12 15V5M6 5h12"),
    "Geofone": ("#c5a1ff","#753cce","#412080","M3 16v-4a9 9 0 0 1 18 0v4M3 13h4v7H5a2 2 0 0 1-2-2Zm18 0h-4v7h2a2 2 0 0 0 2-2ZM10 13v3m4-5v6"),
    "Pitometria": ("#5fe2fd","#007dba","#003b66","M3 18a10 10 0 1 1 18 0ZM12 15l5-6M5 10l1 1m6-5v1m7 6h-1"),
    "Mapeamento": ("#a3e779","#36803e","#184021","M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3ZM9 3v15m6-12v15"),
    "Monitoramento": ("#ff97bd","#c6296c","#751943","M2 13h5l3-9 4 16 3-10 2 3h3"),
    "Validação": ("#8eabff","#4148bb","#20265e","M3 11 5.8 5Q6.2 4 8 4H16Q17.8 4 18.2 5L21 11V18H3ZM3 11H21M2 9H4M20 9H22M6 14.5H8M16 14.5H18M5 18V20M19 18V20"),
    "Outra atividade": ("#9caec4","#42546f","#19283c","M17 10A7 7 0 1 1 3 10a7 7 0 1 1 14 0ZM15 15l6 6"),
}


@lru_cache(maxsize=128)
def pin(equipe, quantidade):
    import base64
    if equipe == "A direcionar":
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="240" viewBox="0 0 100 120">
        <defs>
          <linearGradient id="ouro" x2="1" y2=".25"><stop stop-color="#fff9ab"/><stop offset=".35" stop-color="#ffeb21"/><stop offset=".78" stop-color="#ffd000"/><stop offset="1" stop-color="#ef9d00"/></linearGradient>
          <radialGradient id="s"><stop stop-color="#182338" stop-opacity=".65"/><stop offset="1" stop-color="#182338" stop-opacity="0"/></radialGradient>
        </defs>
        <ellipse cx="52" cy="108" rx="34" ry="10" fill="url(#s)"/>
        <g stroke-linejoin="round" stroke="#3c3013" stroke-width="5" fill="url(#ouro)">
          <path d="M27 22 Q25 7 39 7 H57 Q71 7 69 22 L60 65 Q59 72 52 72 H44 Q37 72 36 65Z"/>
          <circle cx="48" cy="92" r="14"/>
        </g>
        <path d="M41 15 Q34 15 36 25 L40 44 M42 90 Q43 86 48 86" stroke="white" stroke-linecap="round" stroke-width="5" fill="none" opacity=".8"/>
        </svg>"""
        return {"url":"data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode(),
                "width":200,"height":240,"anchorX":96,"anchorY":214,"mask":False}
    luz, cor, fundo, desenho = ICONES[equipe]
    selo = ""
    if quantidade > 1:
        selo = f'<circle cx="78" cy="21" r="17" fill="#10243e" stroke="white" stroke-width="3"/><text x="78" y="28" text-anchor="middle" font-family="sans-serif" font-weight="bold" font-size="20" fill="white">{min(99, quantidade)}</text>'
    preenchimento = "white" if equipe=="EMEC" else "none"
    svg = f"""<svg xmlns:xlink="http://www.w3.org/1999/xlink" xmlns="http://www.w3.org/2000/svg" width="200" height="240" viewBox="0 0 100 120">
    <defs>
      <radialGradient id="s"><stop stop-color="#07142b" stop-opacity=".64"/><stop offset="1" stop-color="#07142b" stop-opacity="0"/></radialGradient>
      <linearGradient id="g" x2=".9" y2=".65"><stop stop-color="{luz}"/><stop offset=".44" stop-color="{cor}"/><stop offset="1" stop-color="{fundo}"/></linearGradient>
      <linearGradient id="r" x2="0" y2="1"><stop stop-color="white"/><stop offset=".45" stop-color="#eff5fa"/><stop offset="1" stop-color="#9cafc3"/></linearGradient>
      <radialGradient id="b" cx=".38" cy=".25" r=".8"><stop stop-color="{luz}"/><stop offset=".6" stop-color="{cor}"/><stop offset="1" stop-color="{fundo}"/></radialGradient>
      <path id="p" d="M48 107C40 94 9 69 9 44a39 39 0 1 1 78 0c0 25-31 50-39 63Z"/>
    </defs>
    <ellipse cx="54" cy="108" rx="36" ry="10" fill="url(#s)"/>
    <use xlink:href="#p" transform="translate(3 3)" fill="{fundo}" stroke="white" stroke-width="3"/>
    <use xlink:href="#p" fill="url(#g)" stroke="{fundo}" stroke-width="1.4"/>
    <path d="M14 41A35 35 0 0 1 60 11" stroke="white" stroke-width="3" opacity=".55" fill="none" stroke-linecap="round"/>
    <circle cx="48" cy="46" r="31" fill="{fundo}"/>
    <circle cx="48" cy="43" r="31" fill="url(#r)"/>
    <circle cx="48" cy="43" r="26" fill="url(#b)" stroke="{fundo}" stroke-width="1.5"/>
    <path d="{desenho}" transform="translate(26.4 21.4) scale(1.8)" fill="{preenchimento}" stroke="white" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round"/>
    {selo}</svg>"""
    return {"url":"data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode(),
            "width":200,"height":240,"anchorX":96,"anchorY":214,"mask":False}


ATIVO = re.compile(r"\b(?:THE|PCO|REL|ETA|EAT|EEA|RAP|CR)[- ]*\d{2,6}\b", re.I)
SEM = "Sem vínculo no mapa"


def interpretar_comunicado(texto, nomes):
    cadastro = {limpar_nome_bairro(n):n for n in nomes}
    partes = re.split(r"(?m)^[ \t>*-]*📍\s*", texto.strip())
    registros = []
    for bloco in partes[1:]:
        linhas = [l.strip(" \t*•") for l in bloco.splitlines() if l.strip(" \t*•")]
        if not linhas:
            continue
        local = linhas[0].strip(": ")
        principal = local.split("(")[0].strip()
        opcoes = [principal] + re.findall(r"\(([^)]+)\)", local)
        bairro = next((cadastro[limpar_nome_bairro(n)] for n in opcoes if limpar_nome_bairro(n) in cadastro), SEM)
        if bairro == SEM and limpar_nome_bairro(principal) == "CAMBOA":
            bairro = cadastro.get("CAMBOAS", SEM)
        candidatos = [cadastro.get(limpar_nome_bairro(n)) for n in re.split(r"\s+e\s+|\s*[/,]\s*", principal, flags=re.I)]
        corpo = "\n".join(linhas[1:])
        trechos = re.split(r"\n(?=(?:THE|PCO|REL|ETA|EAT|EEA|RAP|CR)[- ]*\d{2,6}\b)", corpo, flags=re.I)
        for descricao in trechos:
            t = normalizar_texto(descricao)
            destino = bairro
            if len(candidatos)>1:
                citados = {n for n in candidatos if n and normalizar_texto(n) in t}
                destino = next(iter(citados)) if len(citados)==1 else SEM
            ativo = ", ".join(a.upper() for a in ATIVO.findall(descricao))
            equipe = next((e for e in ICONES if e != "Validação" and normalizar_texto(e) in t), "")
            if not equipe and re.search(r"\b(?:EQUIPE|TIME)\s+(?:DE\s+)?VALIDACAO\b", t):
                equipe = "Validação"
            if not equipe and "RECUPERACAO" in t:
                equipe = "Monitoramento"
            if re.search(r"\b(DESABASTECIMENTO|FALTA DE AGUA)\b", t) and not re.search(r"SEM |NAO |NORMALIZ|RECUPERAC", t):
                tipo = "Desabastecimento"
            elif "FORA DE OPERACAO" in t:
                tipo = "Ativo fora de operação"
            elif "RECUPERACAO" in t:
                tipo = "Recuperação do abastecimento"
            elif "VAZAMENTO" in t or "GEOFONE" in t:
                tipo = "Mapeamento e vazamentos" if "MAPEAMENTO" in t else "Investigação de vazamentos"
            elif "REGISTRO" in t:
                tipo = "Validação de registros"
            elif "POCO" in t or ativo and "VERIFICACAO" in t:
                tipo = "Validação de ativos"
            elif "PITOMETRIA" in t or "VAZAO" in t:
                tipo = "Diagnóstico hidráulico"
            else:
                tipo = "Investigação operacional"
            fase = PENDENTE
            if "EM RECUPERACAO" in t:
                fase = "Em recuperação"
            elif "NA ROTA" in t or "EM ROTA" in t:
                fase = "Em rota"
            elif re.search(r"EM ANDAMENTO|REALIZANDO|EM EXECUCAO|NO LOCAL", t):
                fase = "Em execução"
            elif re.search(r"SERA |SEGUIRA |REALIZARA |PROGRAMAD", t):
                fase = "Programado"
            registros.append({"Local informado":local, "Bairro":destino, "Ativo":ativo,
                              "Problema":tipo, "Equipe":equipe, "Status":fase,
                              "Direcionamento":descricao})
    return registros


def identidade(r):
    campos = ["Bairro", "Ativo"] if r["Ativo"] else ["Bairro","Local informado","Problema","Equipe","Direcionamento"]
    if r["Bairro"] == SEM:
        campos.append("Local informado")
    return tuple(normalizar_texto(r[k]) for k in campos)


def combinar_pontos(anteriores, novos, hora):
    saida = {identidade(r):r for r in anteriores}
    for r in novos:
        chave = identidade(r)
        anterior = saida.get(chave)
        if anterior and anterior["Status"] == "Concluído" and anterior["Direcionamento"] == r["Direcionamento"]:
            continue
        if chave not in saida or any(saida[chave].get(k)!=v for k,v in r.items()):
            saida[chave] = dict(r, Atualização=hora)
    return list(saida.values())


def salvar_item(lista, indice, equipe, status, relato, resolucao):
    if not relato.strip():
        raise ValueError("Informe o relato do apontamento.")
    item = dict(lista[indice], Equipe=equipe.strip(), Status=status,
                Direcionamento=relato.strip(), Resolução=resolucao.strip() if status=="Concluído" else "",
                Atualização=datetime.now(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y %H:%M"))
    if any(i != indice and identidade(outro)==identidade(item) for i,outro in enumerate(lista)):
        raise ValueError("Já existe outro apontamento igual neste bairro.")
    lista[indice] = item


def iniciar_direcionamento(lista, bairro, indice, equipe, fase, acao, ativo):
    equipe = (equipe or "").strip()
    if not equipe or not acao.strip() or fase not in FASES[1:-1]:
        raise ValueError("Informe a equipe, a etapa e a ação definida.")
    if indice is None:
        if any(r["Bairro"] == bairro and r["Status"] != "Concluído" for r in lista):
            raise ValueError("Já existe um ponto ativo. Use o cartão correspondente.")
        ponto = {"Bairro":bairro, "Local informado":bairro, "Ativo":ativo.strip(),
                 "Problema":"Reclamação e baixa pressão", "Direcionamento":""}
    else:
        ponto = lista[indice]
        if ponto["Bairro"] != bairro or ponto["Status"] != PENDENTE:
            raise ValueError("O ponto já foi atualizado. Confira a ficha.")
    relato = ponto["Direcionamento"].strip()
    if relato:
        relato += "\n\nAção definida: "
    novo = dict(ponto, Equipe=equipe, Status=fase, Direcionamento=relato + acao.strip(),
                Atualização=datetime.now(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y %H:%M"))
    if any(i != indice and identidade(r) == identidade(novo) for i,r in enumerate(lista)):
        raise ValueError("Já existe um registro para este ativo. Edite ou reabra o ponto existente.")
    if indice is None:
        lista.append(novo)
    else:
        lista[indice] = novo


def botao_direcionar(lista, bairro, usuario, municipio, indice=None):
    ponto = lista[indice] if indice is not None else {}
    chave = hashlib.sha256(repr((usuario, municipio, bairro, indice, ponto)).encode()).hexdigest()
    with st.popover("Iniciar direcionamento", width="stretch"):
        st.text(bairro)
        with st.form("pd_iniciar_" + chave):
            atual = ponto.get("Equipe", "")
            opcoes = list(dict.fromkeys([*ICONES, *([atual] if atual else [])]))
            equipe = st.selectbox("Equipe responsável", opcoes, index=opcoes.index(atual) if atual else None,
                                  accept_new_options=True, placeholder="Selecione ou digite a equipe")
            fase = st.selectbox("Status inicial", FASES[1:-1])
            ativo = st.text_input("Ativo (opcional)") if indice is None else ponto["Ativo"]
            acao = st.text_area("Ação definida", placeholder="Descreva a orientação dada à equipe.")
            if st.form_submit_button("Confirmar direcionamento", type="primary"):
                try:
                    iniciar_direcionamento(lista, bairro, indice, equipe, fase, acao, ativo)
                except ValueError as erro:
                    st.warning(str(erro))
                else:
                    st.session_state["pd_aviso"] = f"{bairro} · {equipe} · {fase}"
                    st.rerun()


def cartao(lista, indice, usuario, municipio):
    item = lista[indice]
    fechado = item["Status"] == "Concluído"
    chave = hashlib.sha256(repr((usuario,municipio,indice,item)).encode()).hexdigest()
    with st.container(border=True):
        st.text(" · ".join(filter(None,[item["Ativo"],item["Equipe"],item["Status"]])))
        st.caption(item["Local informado"] + " · " + item["Problema"])
        st.text(item["Direcionamento"])
        if fechado:
            st.success("Resolvido · " + item.get("Atualização",""))
            if item.get("Resolução"):
                st.text(item["Resolução"])
        if item["Status"] == PENDENTE:
            botao_direcionar(lista, item["Bairro"], usuario, municipio, indice)
        esq, dir_ = st.columns(2)
        with esq.popover("Editar", width="stretch"):
            with st.form("pd_editar_"+chave):
                opcoes = list(dict.fromkeys(["", *ICONES, item["Equipe"]]))
                equipe = st.selectbox("Equipe", opcoes, index=opcoes.index(item["Equipe"]),
                                      format_func=lambda e:e or "Não definida", accept_new_options=True)
                status = st.selectbox("Status", FASES, index=FASES.index(item["Status"]))
                relato = st.text_area("Relato do ponto", item["Direcionamento"])
                nota = st.text_area("Resolução (opcional ao concluir)",item.get("Resolução",""))
                if st.form_submit_button("Salvar alterações", type="primary"):
                    try:
                        salvar_item(lista, indice, equipe or "", status, relato, nota)
                    except ValueError as erro:
                        st.warning(str(erro))
                    else:
                        st.rerun()
        if not fechado:
            with dir_.popover("Resolver", width="stretch"):
                with st.form("pd_resolver_"+chave):
                    st.caption("Concluir apenas este apontamento e retirar sua sinalização ativa.")
                    nota = st.text_area("Como foi resolvido? (opcional)")
                    if st.form_submit_button("Marcar como resolvido", type="primary"):
                        salvar_item(lista, indice, item["Equipe"], "Concluído", item["Direcionamento"], nota)
                        st.rerun()


def grupo_pontos(usuario, municipio):
    return st.session_state.setdefault("pd_comunicados", {}).setdefault((usuario,municipio), [])


@st.dialog("Pontos de Atenção Operacionais", width="large")
def janela_pontos(usuario, municipio, nomes):
    exigir_acesso_modulo("teste")
    salvos = grupo_pontos(usuario, municipio)
    prefixo = f"pd_import_{usuario}_{municipio}"
    modo = st.radio("Operação", ["Importar comunicado","Revisar registros"], horizontal=True, key=prefixo+"_modo")
    importar = modo == "Importar comunicado"
    if importar:
        texto = st.text_area("Cole o comunicado completo", height=200, key=prefixo+"_texto",
            placeholder="📍 Torquato Neto\nPoço THE-019 fora de operação, pendente atuação da EMEC.")
        if not texto.strip():
            st.caption("Inicie cada local com 📍 e escreva o relato nas linhas seguintes.")
            return
        base = interpretar_comunicado(texto, nomes)
        if not base:
            st.warning("Não encontrei locais. Inicie cada bloco com 📍 e o nome do local.")
            return
        st.caption("Confira as sugestões antes de aplicar. O mesmo ativo no mesmo bairro será atualizado. Os demais registros serão mantidos.")
    else:
        base = [{k:v for k,v in r.items() if k!="Atualização"} for r in salvos]
        if not base:
            st.info("Nenhum comunicado registrado nesta sessão.")
            return
        tabela_pontos = pd.DataFrame(salvos)
        csv_pontos = tabela_pontos.replace(r"^([=+@-])", r"'\1", regex=True).to_csv(index=False, sep=";")
        st.download_button("Baixar pontos em CSV", csv_pontos.encode("utf-8-sig"),
                           file_name=f"pontos_{municipio}.csv", mime="text/csv")
        st.caption("Edite, adicione ou remova linhas e salve para substituir a lista deste município.")
    st.markdown(f"**{municipio} · {len(base)} apontamentos**")
    if importar and any(limpar_nome_bairro(r["Local informado"]) == "CAMBOA" and r["Bairro"] == "Camboas" for r in base):
        st.info("Confira a correspondência sugerida de Camboa com Camboas.")
    st.caption("Use a rolagem horizontal para revisar o relato completo. Os locais sem vínculo ficam na lista até a definição do bairro.")
    chave = prefixo + modo + hashlib.sha256(repr(base).encode()).hexdigest()
    editado = st.data_editor(pd.DataFrame(base), hide_index=True, num_rows="dynamic",
        key=chave, use_container_width=True, column_config={
          "Bairro":st.column_config.SelectboxColumn(options=[SEM]+nomes, required=True, width="medium"),
          "Status":st.column_config.SelectboxColumn(options=FASES, required=True, width="medium"),
          "Direcionamento":st.column_config.TextColumn(width="large"),
          "Local informado":st.column_config.TextColumn(width="medium")})
    itens = [{k:str(v).strip() for k,v in r.items()} for r in editado.fillna("").to_dict("records")]
    faltam = sum(r["Bairro"] == SEM for r in itens)
    if faltam:
        st.warning(f"{faltam} apontamento(s) sem vínculo no mapa.")
    if st.button("Aplicar ao painel" if importar else "Salvar revisão", type="primary", key=prefixo+"_aplicar"):
        if (importar and not itens) or any(not r["Direcionamento"] or not r["Local informado"] or
                r["Bairro"] not in nomes+[SEM] or r["Status"] not in FASES for r in itens):
            st.error("Preencha local, bairro ou opção sem vínculo, status e relato em cada linha.")
            return
        if len({identidade(r) for r in itens}) != len(itens):
            st.error("Há linhas duplicadas ou o mesmo ativo repetido no bairro. Consolide os relatos antes de salvar.")
            return
        hora = datetime.now(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y %H:%M")
        for item in itens:
            if item["Status"] != "Concluído":
                item.pop("Resolução", None)
        salvos[:] = combinar_pontos(salvos if importar else [], itens, hora)
        st.session_state["pd_aviso"] = f"Painel atualizado. {len(salvos)} apontamentos na sessão, incluindo os concluídos."
        st.rerun()


def marcador_ponto(geom, nome, itens, pendente=False):
    from shapely.geometry import shape
    area = shape(geom)
    if area.is_empty:
        return None
    ponto = area.representative_point()
    grupos = {"A direcionar": []} if pendente else {}
    for item in itens:
        if item["Status"] == PENDENTE:
            grupos.setdefault("A direcionar", []).append(item)
            continue
        equipe = next((e for e in ICONES if normalizar_texto(e) == normalizar_texto(item["Equipe"])), "Outra atividade")
        grupos.setdefault(equipe, []).append(item)
    saida = []
    for i, (equipe, lista) in enumerate(grupos.items()):
        detalhes = " · ".join(" ".join(filter(None,[r["Ativo"],r["Status"]])) for r in lista)
        saida.append({"posicao":[ponto.x,ponto.y], "bairro":nome, "equipe":equipe,
                      "tamanho":28 if equipe == "A direcionar" else 48,
                      "icone":pin(equipe,len(lista)), "status":equipe+(" · "+detalhes if detalhes else ""),
                      "deslocamento":[(i-(len(grupos)-1)/2)*37,0]})
    return saida


@st.fragment(run_every=60)
def painel():
    exigir_acesso_modulo("teste")
    if st.button("← Voltar ao Menu Principal", key="laboratorio_voltar_menu"):
        st.switch_page("app.py")
    st.caption("PRISMA COI   /   AMBIENTE DE TESTE")
    st.title("🧭 Painel de Direcionamento")
    with st.spinner("Carregando a camada municipal de bairros..."):
        feicoes = bairros_do_farol()
    cidades = sorted({b["municipio"] for b in feicoes if b.get("municipio")})
    if not cidades:
        st.error("Nenhum bairro carregado. Confira os arquivos em geodados/municipios.")
        return
    a, b = st.columns([1, 2])
    municipio = a.selectbox("Município", cidades, index=cidades.index("TERESINA") if "TERESINA" in cidades else 0)
    linhas = preparar_mapa(feicoes, municipio)
    nomes = sorted({linha["bairro"] for linha in linhas})
    if not nomes:
        st.warning("Não há polígonos disponíveis para este município.")
        return
    campo = f"pd_bairro_{municipio}"
    bairro = b.selectbox("Bairro", nomes, index=None, placeholder="Pesquise ou clique no mapa", key=campo)
    usuario = str(st.session_state.get("prisma_usuario_id") or st.session_state.get("usuario_logado", ""))
    estados = dict.fromkeys(nomes, "Sem registro")
    hoje = datetime.now(ZoneInfo("America/Fortaleza")).date()
    resumo = None
    sinalizados = set()
    if tem_acesso_modulo("1") and tem_acesso_modulo("3"):
        try:
            with st.spinner("Consultando reclamações e medições..."):
                pedidos = pedidos_farol()
                medidas, hora = medidas_pressao()
                resumo, sem_area = cruzar(pedidos, medidas, feicoes, municipio, nomes, hoje, hoje, hora.isoformat())
        except Exception:
            import logging
            logging.exception("Falha na leitura integrada do Painel de Direcionamento")
            st.error("Cruzamento indisponível. Confira as fontes dos módulos 1 e 3. A consulta será repetida automaticamente.")
        else:
            sinalizados = {n for n, r in resumo.items() if r["os"] and r["baixas"]}
            st.caption(f"Acompanhamento de {hoje:%d/%m/%Y} · Bases consultadas às {hora:%H:%M:%S} · Atualização automática a cada minuto.")
            if sum(sem_area):
                st.warning(f"Sem correspondência no mapa: {sem_area[0]} reclamações e {sem_area[1]} medições abaixo de 10 mca.")
    else:
        st.warning("O cruzamento exige acesso aos módulos 1 e 3.")
    for n in sinalizados:
        if estados[n] == "Sem registro":
            estados[n] = "A direcionar"
    registros = grupo_pontos(usuario, municipio)
    anteriores = st.session_state.get("pd_fichas_" + usuario, {}).pop(municipio, {})
    for nome, ficha in anteriores.items():
        registros.append({"Bairro":nome,"Local informado":nome,"Equipe":"","Ativo":"",
                          "Problema":ficha["Problema"],"Direcionamento":ficha["Direcionamento"] or ficha["Problema"],
                          "Status":"Programado" if ficha["Direcionamento"] else PENDENTE,
                          "Atualização":ficha["Atualização"]})
    por_bairro = {}
    for r in registros:
        if r["Bairro"] in estados and r["Status"] == "Concluído":
            estados[r["Bairro"]] = "Resolvido"
        elif r["Bairro"] in estados:
            por_bairro.setdefault(r["Bairro"], []).append(r)
    for n, itens in por_bairro.items():
        estados[n] = "A direcionar" if any(i["Status"]==PENDENTE for i in itens) else "Direcionado"
    pintados = sinalizados | set(por_bairro)
    colunas = st.columns(4)
    for col, (titulo, valor) in zip(colunas, [
        ("Bairros mapeados", len(nomes)), ("Bairros sinalizados", len(pintados) if resumo is not None or pintados else "—"),
        ("A direcionar", list(estados.values()).count("A direcionar")),
        ("Direcionados", list(estados.values()).count("Direcionado")),
    ]):
        col.metric(titulo, valor, border=True)

    if st.button("Pontos de Atenção Operacionais", key="pd_comunicado", use_container_width=True):
        st.session_state["pd_abrir"] = (usuario, municipio, nomes)
        st.rerun()
    if aviso := st.session_state.pop("pd_aviso", None):
        st.success(aviso)

    mapa, detalhe = st.columns([2.2, 1])
    with mapa:
        st.markdown('<span style="background:#ffbda5;color:#40271e;padding:3px 9px;border-radius:5px">Reclamação + pressão abaixo de 10 mca</span>　🟡 Comunicado　🟢 Recuperação　🔴 Desabastecimento informado', unsafe_allow_html=True)
        for linha in linhas:
            nome = linha["bairro"]
            linha["status"] = estados[nome]
            if resumo is not None:
                info = resumo[nome]
                linha["status"] = f"{info['os']} reclamações · {info['baixas']} medições abaixo de 10 mca"
            itens = por_bairro.get(nome, [])
            linha["cor"] = CORES["Sem registro"]
            if nome in pintados:
                linha["cor"] = PASTEL if nome in sinalizados else [255, 218, 112, 160]
            if itens:
                linha["status"] += "\n" + " · ".join((r["Ativo"] or r["Equipe"] or r["Problema"]) + " — " + r["Status"] for r in itens)
                if all(r["Status"]=="Em recuperação" for r in itens):
                    linha["cor"] = [137, 218, 170, 175]
                if any(normalizar_texto(r["Problema"]) in ("DESABASTECIMENTO", "FALTA DE AGUA") for r in itens):
                    linha["cor"] = [248, 134, 134, 185]
            linha["borda"] = [0, 93, 230, 255] if nome == bairro else [100, 116, 139, 175]
            linha["espessura"] = 4 if nome == bairro else 1
        # Mesmo formato do Farol. O interior transparente continua clicável.
        feicoes_mapa = [
            {"type": "Feature", "bairro": linha["bairro"], "status": linha["status"],
             "geometry": geometria_visual(linha, linhas, pintados),
             "properties": {k: linha[k] for k in ("bairro", "status", "cor", "borda", "espessura")}}
            for linha in linhas
        ]
        camada = pdk.Layer(
            "GeoJsonLayer", data={"type": "FeatureCollection", "features": feicoes_mapa},
            id="bairros", pickable=True, auto_highlight=False, filled=True, stroked=True,
            get_fill_color="properties.cor", get_line_color="properties.borda",
            get_line_width="properties.espessura", line_width_units="'pixels'",
            line_width_min_pixels=1, line_width_max_pixels=4, line_joint_rounded=True,
        )
        camadas = [camada]
        marcadores = {}
        for f in feicoes_mapa:
            n = f["bairro"]
            if (n in por_bairro or estados[n] == "A direcionar") and n not in marcadores:
                ponto = marcador_ponto(f["geometry"], n, por_bairro.get(n, []), estados[n] == "A direcionar")
                if ponto:
                    marcadores[n] = ponto
        pins = [p for grupo in marcadores.values() for p in grupo]
        if pins:
            camadas.append(pdk.Layer("IconLayer", id="equipes", data=pins,
                get_position="posicao", get_icon="icone", get_pixel_offset="deslocamento",
                get_size="tamanho", size_units="'pixels'", billboard=True, pickable=True))
        deck = pdk.Deck(layers=camadas, initial_view_state=enquadramento(linhas),
                        map_provider="carto", map_style="light",
                        tooltip={"text": "{bairro}\n{status}"})
        chave = f"pd_mapa_v2_{municipio}"
        ordem = tuple(l["bairro"] for l in linhas)
        st.pydeck_chart(deck, height=530, key=chave, selection_mode="single-object",
                        on_select=lambda: selecionar_mapa(chave, campo, ordem, tuple(p["bairro"] for p in pins)))
        st.caption("Contorno azul indica seleção. Os símbolos representam equipes ou atividades do bairro, sem indicar a posição exata do ativo.")
        if marcadores:
            legenda = "".join(
                f'<span style="display:inline-flex;align-items:center;margin-right:14px"><img width="27" height="33" src="{pin(e,1)["url"]}">{e}</span>'
                for e in ("A direcionar", *ICONES) if any(p["equipe"] == e for p in pins))
            st.markdown(legenda, unsafe_allow_html=True)
            st.caption("O número no marcador indica quantos apontamentos ativos estão agrupados.")
    with detalhe:
        st.subheader("Ficha do bairro")
        if bairro is None:
            st.info("Selecione um bairro para consultar e atualizar os apontamentos.")
        else:
            st.text(bairro)
            if resumo is not None:
                info = resumo[bairro]
                st.write(f"**{info['os']}** reclamações · **{info['baixas']}** medições abaixo de 10 mca")
                if info["minima"] is not None:
                    st.caption(f"Menor pressão registrada · {info['minima']:.2f} mca".replace(".", ","))
                if bairro in sinalizados:
                    st.info("Reclamação e baixa pressão hoje.")
            if tem_acesso_modulo("3"):
                try:
                    if resumo is not None:
                        protocolos = resumo[bairro]["protocolos"]
                    else:
                        localizar = localizador(feicoes, municipio)
                        protocolos = {normalizar_texto(r["Nº da O.S"]) for r in pedidos_farol().to_dict("records")
                                      if normalizar_municipio(r["Cidade"]) == municipio
                                      and dia_base(r["Dt. Emissão"]) == hoje and localizar(r) == bairro}
                    notas, avisos = observacoes_bairro(feicoes, bairro, municipio, protocolos, hoje)
                except Exception:
                    notas, avisos = [], ["As observações do Farol estão temporariamente indisponíveis."]
                if notas:
                    with st.container(border=True):
                        st.markdown("**Observações do Farol Operacional**")
                        for origem, data, texto in notas:
                            st.caption(" · ".join(filter(None, [origem, data])))
                            st.text(texto)
                for aviso in dict.fromkeys(avisos):
                    st.caption(aviso)
            indices = [i for i, r in enumerate(registros) if r["Bairro"] == bairro]
            if estados[bairro] == "A direcionar" and not por_bairro.get(bairro):
                botao_direcionar(registros, bairro, usuario, municipio)
            elif not indices:
                st.caption("Nenhum apontamento do comunicado neste bairro.")
            for indice in sorted(indices, key=lambda i: registros[i]["Status"] == "Concluído"):
                cartao(registros, indice, usuario, municipio)
            if estados[bairro] == "Resolvido" and bairro in sinalizados:
                st.caption("Os apontamentos foram resolvidos. A cor indica os dados de hoje dos módulos 1 e 3.")
        st.caption("Registros mantidos apenas nesta sessão.")
    if resumo is not None:
        listar_pontos(resumo, sinalizados, estados, campo)

painel()

abrir = st.session_state.pop("pd_abrir", None)
if abrir and abrir[0] == str(st.session_state.get("prisma_usuario_id") or st.session_state.get("usuario_logado", "")):
    janela_pontos(*abrir)
