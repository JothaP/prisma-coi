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
from auth import exigir_acesso_modulo
from farol_eventos_relatorio_integrado import bairros_do_farol

st.set_page_config(page_title="Painel de Direcionamento | PRISMA", page_icon="🧭", layout="wide")
exigir_acesso_modulo("teste")

CORES = {
    "Sem registro": [100, 116, 139, 0],
    "A direcionar": [223, 71, 52, 165],
    "Direcionado": [0, 139, 128, 155],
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


def painel():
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
    colunas = st.columns(4)
    for col, (titulo, valor) in zip(colunas, [
        ("Bairros mapeados", len(nomes)), ("Com problema registrado", len(fichas)),
        ("A direcionar", list(estados.values()).count("A direcionar")),
        ("Direcionados", list(estados.values()).count("Direcionado")),
    ]):
        col.metric(titulo, valor, border=True)

    mapa, detalhe = st.columns([2.2, 1])
    with mapa:
        st.caption("Apenas divisas = sem registro　 🔴 A direcionar　 🟢 Direcionado　 🔵 Contorno da seleção")
        for linha in linhas:
            nome = linha["bairro"]
            linha["status"] = estados[nome]
            linha["cor"] = CORES[estados[nome]]
            linha["borda"] = [0, 93, 230, 255] if nome == bairro else [100, 116, 139, 175]
            linha["espessura"] = 4 if nome == bairro else 1
        # Mesmo formato do Farol. O interior transparente continua clicável.
        feicoes_mapa = [
            {"type": "Feature", "bairro": linha["bairro"], "status": linha["status"],
             "geometry": {"type": "Polygon", "coordinates": linha["poligono"]},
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
        st.caption("Use a roda do mouse para ampliar e arraste para navegar. Sem registro indica ausência de apontamento.")
    with detalhe:
        st.subheader("Ficha do bairro")
        if bairro is None:
            st.info("Selecione um bairro para registrar o problema e o direcionamento dado.")
        else:
            ficha = fichas.get(bairro, {})
            st.text(bairro)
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
