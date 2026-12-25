"""Fontes e regras comuns ao mapa e às notificações do Painel de Direcionamento."""
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
import hashlib
import json
from functools import lru_cache
from farol_eventos_relatorio_integrado import (
    limpar_nome_bairro, nomes_reconhecidos_feicao, normalizar_municipio,
    normalizar_texto, normalizar_cabecalho, ponto_em_bairro, parse_float,
)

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


@st.cache_data(ttl=55, max_entries=2, show_spinner=False)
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
    return aplicar_correcoes(pedidos, correcoes, chave_os), datetime.now(ZoneInfo("America/Fortaleza"))


@st.cache_data(ttl=55, max_entries=2, show_spinner=False)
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


PENDENTE = "Pendente de direcionamento"



def bases():
    pedidos, leitura = pedidos_farol()
    medidas, hora = medidas_pressao()
    return pedidos, medidas, hora, (leitura.isoformat(), hora.isoformat())


@st.cache_data(ttl=15, show_spinner=False)
def sinais_compartilhados():
    from prisma_backend import _tabela
    return _tabela("prisma_m9_sinais", params={"select":"geracao,sinais"})[0]


def nova_apos_resolucao(item, hoje, total, baixas):
    base = item.get("_base") or {}
    if not base:
        return False
    if base["dia"] != hoje.strftime("%d/%m/%Y"):
        return bool(total and baixas)
    return total > base.get("os",total) or baixas > base.get("baixas",baixas)
