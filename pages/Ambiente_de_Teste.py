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


@st.cache_data(ttl=60, max_entries=2, show_spinner=False)
def fontes():
    import gspread
    from google.oauth2.service_account import Credentials
    from historico_pressao_supabase import combinar_modulo1
    from farol_coordenadas_os import NOME_ABA, interpretar_historico, aplicar_correcoes

    conf = st.secrets["gcp_json"]
    cliente = gspread.authorize(Credentials.from_service_account_info(
        json.loads(conf) if isinstance(conf, str) else dict(conf),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]))
    farol = cliente.open_by_key(st.secrets["farol_producao_spreadsheet_id"])
    pedidos = quadro(farol.worksheet("PONTOS").get_all_values(),
                     ["Cidade", "Bairro", "Dt. Emissão"] +
                     [c for c in CABECALHO_PONTOS if c not in ("Cidade", "Bairro", "Dt. Emissão")])
    try:
        correcoes = interpretar_historico(farol.worksheet(NOME_ABA).get_all_values())
    except gspread.WorksheetNotFound:
        correcoes = {}
    pedidos = aplicar_correcoes(pedidos, correcoes, chave_os)
    planilha = cliente.open_by_key("15iN3YEGyxk3l1ZKaHJJp-BvTfVHqpd7gL1GX3RbAKUU")
    valores, _ = combinar_modulo1(planilha.worksheet("baixa_pressao").get_all_values())
    medidas = quadro(valores, ["Municipio", "Data", "Pressao_MCA", "Bairro", "Latitude", "Longitude", "ID"])
    return pedidos, medidas, datetime.now(ZoneInfo("America/Fortaleza"))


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
    resumo = {n: {"os":0, "baixas":0, "minima":None} for n in nomes}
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
    return resumo, sem_area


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


def selecionar_mapa(chave, campo, nomes):
    selecao = st.session_state[chave]["selection"]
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


def situacao(ficha):
    if not ficha:
        return "Sem registro"
    return "Direcionado" if ficha["Direcionamento"] else "A direcionar"


def listar_pontos(resumo, sinalizados, estados, chave):
    if sinalizados:
        st.dataframe(pd.DataFrame([{"Bairro":n, "Reclamações":resumo[n]["os"],
            "Medições abaixo de 10 mca":resumo[n]["baixas"], "Mínima (mca)":resumo[n]["minima"],
            "Situação":"Direcionado" if estados[n]=="Direcionado" else "A direcionar"}
            for n in sorted(sinalizados)]), key=chave, hide_index=True, use_container_width=True)
    else:
        st.caption("Nenhum bairro reuniu os dois critérios hoje.")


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
    fichas = st.session_state.setdefault("pd_fichas_" + usuario, {}).setdefault(municipio, {})
    estados = {nome: situacao(fichas.get(nome)) for nome in nomes}
    hoje = datetime.now(ZoneInfo("America/Fortaleza")).date()
    resumo = None
    sinalizados = set()
    if tem_acesso_modulo("1") and tem_acesso_modulo("3"):
        try:
            with st.spinner("Consultando reclamações e medições..."):
                pedidos, medidas, hora = fontes()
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
    colunas = st.columns(4)
    for col, (titulo, valor) in zip(colunas, [
        ("Bairros mapeados", len(nomes)), ("Bairros sinalizados", len(sinalizados) if resumo is not None else "—"),
        ("A direcionar", list(estados.values()).count("A direcionar")),
        ("Direcionados", list(estados.values()).count("Direcionado")),
    ]):
        col.metric(titulo, valor, border=True)

    with st.popover("Pontos de Atenção Operacionais", width="stretch"):
        st.markdown(f"**{municipio} · {hoje:%d/%m/%Y}**")
        if resumo is None:
            st.info("Dados operacionais indisponíveis.")
        else:
            listar_pontos(resumo, sinalizados, estados, "pd_popup")

    mapa, detalhe = st.columns([2.2, 1])
    with mapa:
        st.markdown('<span style="background:#ffbda5;color:#40271e;padding:3px 9px;border-radius:5px">Reclamação + pressão abaixo de 10 mca</span>　 Contorno azul · seleção', unsafe_allow_html=True)
        for linha in linhas:
            nome = linha["bairro"]
            linha["status"] = estados[nome]
            if resumo is not None:
                info = resumo[nome]
                linha["status"] = f"{info['os']} reclamações · {info['baixas']} medições abaixo de 10 mca"
            linha["cor"] = PASTEL if nome in sinalizados else CORES["Sem registro"]
            linha["borda"] = [0, 93, 230, 255] if nome == bairro else [100, 116, 139, 175]
            linha["espessura"] = 4 if nome == bairro else 1
        # Mesmo formato do Farol. O interior transparente continua clicável.
        feicoes_mapa = [
            {"type": "Feature", "bairro": linha["bairro"], "status": linha["status"],
             "geometry": geometria_visual(linha, linhas, sinalizados),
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
        deck = pdk.Deck(layers=[camada], initial_view_state=enquadramento(linhas),
                        map_provider="carto", map_style="light",
                        tooltip={"text": "{bairro}\n{status}"})
        chave = f"pd_mapa_v2_{municipio}"
        ordem = tuple(l["bairro"] for l in linhas)
        st.pydeck_chart(deck, height=530, key=chave, selection_mode="single-object",
                        on_select=lambda: selecionar_mapa(chave, campo, ordem))
        st.caption("Use a roda do mouse para ampliar e arraste para navegar. A cor indica a presença dos dois sinais, independentemente do direcionamento.")
    with detalhe:
        st.subheader("Ficha do bairro")
        if bairro is None:
            st.info("Selecione um bairro para registrar o problema e o direcionamento dado.")
        else:
            ficha = fichas.get(bairro, {})
            st.text(bairro)
            if resumo is not None:
                info = resumo[bairro]
                st.write(f"**{info['os']}** reclamações · **{info['baixas']}** medições abaixo de 10 mca")
                if info["minima"] is not None:
                    st.caption(f"Menor pressão registrada · {info['minima']:.2f} mca".replace(".", ","))
                if bairro in sinalizados:
                    st.info("Reclamação e baixa pressão hoje.")
            st.caption(estados[bairro] + (" · " + ficha["Atualização"] if ficha else ""))
            with st.form(f"pd_form_{usuario}_{municipio}_{bairro}"):
                problema = st.text_area("Problema identificado", ficha.get("Problema", ""), height=110)
                acao = st.text_area("Direcionamento dado", ficha.get("Direcionamento", ""), height=110,
                                    placeholder="Deixe em branco se ainda não houver direcionamento.")
                salvar = st.form_submit_button("Atualizar ficha" if ficha else "Registrar problema",
                                                type="primary", use_container_width=True)
            if salvar:
                if not problema.strip():
                    st.warning("Informe o problema identificado.")
                else:
                    fichas[bairro] = {"Município": municipio, "Bairro": bairro,
                        "Problema": problema.strip(), "Direcionamento": acao.strip(),
                        "Atualização": datetime.now(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y %H:%M")}
                    st.rerun()
        st.caption("Uma ficha por bairro. Salve antes de trocar a seleção. Os dados ficam somente nesta sessão.")
    if resumo is not None:
        st.subheader("Bairros sinalizados")
        listar_pontos(resumo, sinalizados, estados, "pd_tabela")
    st.subheader("Direcionamentos do município")
    if not fichas:
        st.caption("Nenhum problema registrado neste município.")
        return
    tabela = pd.DataFrame([{**f, "Situação": situacao(f)} for f in fichas.values()])
    st.dataframe(tabela, hide_index=True, use_container_width=True)
    csv = tabela.replace(r"^([=+@-])", r"'\1", regex=True).to_csv(index=False, sep=";")
    st.download_button("Baixar registros em CSV", csv.encode("utf-8-sig"),
                       file_name=f"direcionamentos_{municipio}.csv", mime="text/csv")


painel()
