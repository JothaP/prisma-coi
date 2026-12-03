"""Renderização PyDeck/WebGL para os mapas do Farol no laboratório.

Converte objetos cartográficos Folium em camadas GPU sem montar/mostrar
um mapa Leaflet. Mantém a assinatura st_folium para preservar os demais
fluxos do Farol M3, incluindo seleção por coordenadas e ferramentas PDF.
O mapa de correção tem campos de latitude/longitude como alternativa:
seleção de um ponto existente funciona, clique livre no fundo ainda não.
"""
from __future__ import annotations

import html
import math
import re
from collections import defaultdict

import folium
import pydeck as pdk
import streamlit as st


ESTILO_MAPA = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json"


def estilo_mapa_territorial():
    """Retorna uma URL aceita pelo PyDeck, evitando AssertionError.

    O pydeck 0.9 exige map_provider='mapbox' ao receber um estilo como
    dicionário. Como o Farol utiliza o basemap CARTO sem token Mapbox,
    preservamos a URL pública original. A personalização de divisas será
    feita separadamente, sem injetar dicionários em pdk.Deck.
    """
    return ESTILO_MAPA


def _cor(valor, opacidade=200):
    """CSS hex/nome -> RGBA (cor declarada pelo próprio Folium)."""
    if isinstance(valor, (list, tuple)) and len(valor) >= 3:
        return list(valor[:3]) + [opacidade]
    if not isinstance(valor, str):
        valor = ""
    valor = valor.strip().lower()
    codigos = {
        "purple": "#8522a5", "blue": "#1677d2", "red": "#dc2626",
        "orange": "#f28c28", "green": "#15803d", "gray": "#64748b",
        "grey": "#64748b", "yellow": "#eab308", "black": "#101827",
    }
    valor = codigos.get(valor, valor)
    if re.fullmatch(r"#[0-9a-f]{3}", valor):
        valor = "#" + "".join(c * 2 for c in valor[1:])
    if re.fullmatch(r"#[0-9a-f]{6}", valor):
        return [int(valor[i:i+2], 16) for i in (1, 3, 5)] + [opacidade]
    return [37, 99, 235, opacidade]


def _tooltip(elemento):
    for item in getattr(elemento, "_children", {}).values():
        if getattr(item, "_name", "") == "Tooltip":
            return html.unescape(str(getattr(item, "text", "") or ""))
    return ""


def _normalizar_aneis(locations):
    if not locations:
        return []
    # Folium: lista de [lat, lon] ou de anéis de [lat,lon].
    if isinstance(locations[0][0], (float, int)):
        return [[[float(y), float(x)] for x, y in locations]]
    return [
        [[float(y), float(x)] for x, y in anel]
        for anel in locations if anel
    ]


def _elementos_mapa(mapa):
    """Converte estrutura Leaflet/Folium em GeoJSON, raios e marcadores."""
    pontos, circulos, feicoes = [], [], []
    limites = []
    preferencia = None

    def visitar(elemento, grupo="Mapa"):
        nonlocal preferencia
        nome = getattr(elemento, "_name", "")
        if nome == "FitBounds":
            preferencia = getattr(elemento, "bounds", preferencia)
            return
        if nome in {"FeatureGroup", "FeatureGroupSubGroup"}:
            grupo = str(getattr(elemento, "layer_name", grupo))
        elif nome in {"CircleMarker", "Marker", "Circle", "circle"}:
            local = getattr(elemento, "location", [])
            if len(local) >= 2:
                lat, lon = float(local[0]), float(local[1])
                if math.isfinite(lat) and math.isfinite(lon):
                    dica = _tooltip(elemento)
                    conf = getattr(elemento, "options", {}) or {}
                    cor = _cor(
                        conf.get("fillColor") or conf.get("color") or
                        ("purple" if "Concentra" in grupo else "#1677d2")
                    )
                    if nome in {"Circle", "circle"}:
                        circulos.append({
                            "latitude": lat, "longitude": lon,
                            "radius": float(conf.get("radius", 750)),
                            "color": cor,
                            "titulo": dica or grupo, "grupo": grupo,
                        })
                    else:
                        pontos.append({
                            "latitude": lat, "longitude": lon,
                            "color": cor, "titulo": dica or grupo,
                            "grupo": grupo,
                            "radius": float(conf.get("radius", 6) or 6),
                        })
                    limites.append((lat, lon))
            return
        elif nome == "Polygon":
            aneis = _normalizar_aneis(getattr(elemento, "locations", []))
            if aneis:
                conf = getattr(elemento, "options", {}) or {}
                cor = _cor(conf.get("color"), 180)
                feicoes.append({
                    "type": "Feature",
                    "properties": {
                        "titulo": _tooltip(elemento) or grupo,
                        "cor": cor,
                        "preenchimento": _cor(
                            conf.get("fillColor") or conf.get("color"), 48
                        ),
                    },
                    "geometry": {"type": "Polygon", "coordinates": aneis},
                })
            return
        elif nome == "GeoJson":
            dados = getattr(elemento, "data", {}) or {}
            if dados.get("type") == "FeatureCollection":
                for feature in dados.get("features", []):
                    props = dict(feature.get("properties") or {})
                    feicoes.append({
                        "type": "Feature",
                        "properties": {
                            **props,
                            "titulo": str(props.get("bairro") or props.get("nome")
                                          or grupo),
                            "cor": [100, 116, 139, 150],
                            "preenchimento": [100, 116, 139, 0],
                        },
                        "geometry": feature.get("geometry"),
                    })
            return

        for filho in getattr(elemento, "_children", {}).values():
            visitar(filho, grupo)

    visitar(mapa)
    return pontos, circulos, feicoes, limites, preferencia


def _posicao(mapa, limites, ajuste):
    centro = getattr(mapa, "location", [-5.09, -42.80])
    zoom = float(getattr(mapa, "options", {}).get("zoom", 12))
    if ajuste and len(ajuste) >= 2:
        a, b = ajuste[0], ajuste[1]
        lat_min, lat_max = sorted([float(a[0]), float(b[0])])
        lon_min, lon_max = sorted([float(a[1]), float(b[1])])
    elif limites:
        lat_min = min(x for x, y in limites)
        lat_max = max(x for x, y in limites)
        lon_min = min(y for x, y in limites)
        lon_max = max(y for x, y in limites)
    else:
        lat_min = lat_max = float(centro[0])
        lon_min = lon_max = float(centro[1])
    if ajuste or (limites and len(limites) > 1):
        alcance = max(
            lat_max - lat_min,
            (lon_max - lon_min) * max(.15, math.cos(math.radians((lat_min + lat_max) / 2)))
        )
        zoom = max(2.5, min(15, math.log2(35 / max(alcance, .001))))
        centro = [(lat_min + lat_max) / 2, (lon_min + lon_max) / 2]
    return pdk.ViewState(
        latitude=float(centro[0]), longitude=float(centro[1]),
        zoom=float(zoom), pitch=0,
    )


def converter_mapa(mapa):
    pontos, circulos, feicoes, limites, ajuste = _elementos_mapa(mapa)
    camadas = []
    if feicoes:
        camadas.append(pdk.Layer(
            "GeoJsonLayer",
            {"type": "FeatureCollection", "features": feicoes},
            id="farol_pdeck_poligonos",
            pickable=True, stroked=True, filled=True,
            get_line_color="properties.cor",
            get_fill_color="properties.preenchimento",
            line_width_min_pixels=1,
        ))
    if circulos:
        camadas.append(pdk.Layer(
            "ScatterplotLayer", circulos,
            id="farol_pdeck_raios",
            get_position="[longitude, latitude]", get_radius="radius",
            filled=True, stroked=True,
            get_fill_color=[127, 54, 194, 18],
            get_line_color="color", line_width_min_pixels=1.3,
            pickable=False,
        ))
    if pontos:
        # Uma camada para todos os marcadores reduz desenho/transferência.
        camadas.append(pdk.Layer(
            "ScatterplotLayer", pontos, id="farol_pdeck_pontos",
            get_position="[longitude, latitude]",
            get_fill_color="color",
            get_radius=40, radius_min_pixels=4, radius_max_pixels=13,
            pickable=True, auto_highlight=True,
        ))
    return pdk.Deck(
        layers=camadas,
        initial_view_state=_posicao(mapa, limites, ajuste),
        map_style=estilo_mapa_territorial(),
        tooltip={
            "html": "<b>{titulo}</b><br/>{grupo}",
            "style": {"color": "white", "backgroundColor": "#0f172a"},
        },
    )


def _objetos(selecao):
    if selecao is None:
        return {}
    state = selecao.get("selection", {}) if isinstance(selecao, dict) else getattr(selecao, "selection", None)
    if state is None:
        return {}
    return state.get("objects", {}) if isinstance(state, dict) else getattr(state, "objects", {})


def st_folium(mapa, *, height=650, width=None, returned_objects=None,
              key=None, versao_foco=None, **kwargs):
    """Renderiza PyDeck; foco explícito troca só a instância cartográfica.

    A versão do foco altera a chave do widget st.pydeck_chart, forçando
    remount com a vista inicial desejada. O controle de camadas permanece
    com a chave estável original, preservando filtros do operador.
    """
    del width, kwargs
    chave_mapa = str(key or "farol_pdeck_default")
    chave_chart = (
        chave_mapa if versao_foco is None
        else f"{chave_mapa}_foco_{int(versao_foco)}"
    )
    if getattr(mapa, "_farol_pydeck_nativo", False):
        opcoes = mapa.camadas_disponiveis()
        chave_camadas = chave_mapa + "_camadas"
        chave_anteriores = chave_camadas + "_opcoes_anteriores"

        # Migra a seleção antiga uma única vez: Poço / Ativo agora é
        # opcional e significa mostrar TODOS, não ocultar os prioritários.
        chave_versao = chave_camadas + "_modo_pocos_v2"
        chave_versao_logger = chave_camadas + "_modo_loggers_v3"
        opcionais = {"Poço / Ativo", "Logger", "Rótulos de ativos e loggers"}
        anteriores = set(st.session_state.get(chave_anteriores, []))
        if chave_camadas not in st.session_state:
            st.session_state[chave_camadas] = [
                nome for nome in opcoes if nome not in opcionais
            ]
        else:
            selecionadas = set(st.session_state[chave_camadas])
            if not st.session_state.get(chave_versao):
                selecionadas.discard("Poço / Ativo")
            if not st.session_state.get(chave_versao_logger):
                selecionadas.discard("Logger")
            st.session_state[chave_camadas] = [
                nome for nome in opcoes
                if nome in selecionadas or (
                    nome not in anteriores and nome not in opcionais
                )
            ]
        st.session_state[chave_versao] = True
        st.session_state[chave_versao_logger] = True
        st.session_state[chave_anteriores] = list(opcoes)
        # A seleção de uma nova O.S. reativa seu raio e seu destaque.
        if st.session_state.pop(chave_mapa + "_ativar_raio_os", False):
            selecionadas = set(st.session_state[chave_camadas])
            for nome in ("Raio da O.S.", "O.S. em análise"):
                if nome in opcoes:
                    selecionadas.add(nome)
                    st.session_state[f"{chave_mapa}_camada_v2_{nome}"] = True
            st.session_state[chave_camadas] = [
                nome for nome in opcoes if nome in selecionadas
            ]

        # CSS exclusivamente no laboratório: o popover fica sobre a borda
        # superior direita do mapa, como o controle de camadas do Folium.
        # Não altera CSS do módulo 3 nem o renderizador WebGL.
        st.markdown("""
        <style>
        .st-key-farol_pydeck_controle_mapa {
            position: relative;
        }
        .st-key-farol_pydeck_controle_mapa [data-testid="stPopover"] {
            position: absolute;
            top: 12px;
            right: 12px;
            z-index: 20;
            width: auto;
        }
        .st-key-farol_pydeck_controle_mapa [data-testid="stPopover"] > button {
            min-height: 34px;
            border: 1px solid #cbd5e1;
            background: #fff;
            color: #182333;
            box-shadow: 0 1px 5px #0003;
            border-radius: 5px;
            padding: 4px 10px;
        }
        </style>
        """, unsafe_allow_html=True)
        with st.container(key="farol_pydeck_controle_mapa"):
            with st.popover("☷ Camadas", help="Exibir ou ocultar camadas do mapa"):
                st.caption("Camadas visíveis")
                ativas = []
                selecionadas = set(st.session_state[chave_camadas])
                for nome in opcoes:
                    equipamento = nome in {"Poço / Ativo", "Logger"}
                    rotulo = {"Poço / Ativo": "Poços / Ativos — todos",
                              "Logger": "Loggers — todos"}.get(nome, nome)
                    versao = "v3" if nome == "Logger" else "v2"
                    chave_widget = f"{chave_mapa}_camada_{versao}_{nome}"
                    if chave_widget not in st.session_state:
                        st.session_state[chave_widget] = nome in selecionadas
                    marcada = st.checkbox(
                        rotulo,
                        key=chave_widget,
                        help=(
                            "Desmarcado: equipamentos dentro das concentrações "
                            "ou do raio operacional da O.S. selecionada. "
                            "Marcado: todos os cadastrados."
                            if equipamento else None
                        ),
                    )
                    if marcada:
                        ativas.append(nome)
                st.session_state[chave_camadas] = ativas
            grafico = mapa.montar(ativas=ativas)
            stado = st.pydeck_chart(
                grafico, height=height, key=chave_chart,
                on_select="rerun", selection_mode="single-object",
            )
    else:
        grafico = converter_mapa(mapa)
        stado = st.pydeck_chart(
            grafico, height=height, key=chave_mapa,
            on_select="rerun", selection_mode="single-object",
        )
    retorno = {}
    objs = _objetos(stado)
    if objs:
        for itens in objs.values():
            if not itens:
                continue
            ponto = itens[0]
            local = {
                "lat": ponto.get("latitude"),
                "lng": ponto.get("longitude"),
            }
            retorno["last_object_clicked"] = local
            retorno["last_clicked"] = local
            retorno["last_object_clicked_tooltip"] = ponto.get("titulo", "")
            # No mapa único, seleciona por código/protocolo exato em vez da
            # antiga aproximação espacial (que podia confundir pontos coincidentes).
            retorno["objeto_selecionado"] = ponto
            retorno["tipo_objeto"] = ponto.get("camada") or (
                ponto.get("properties", {}).get("grupo", "")
                if isinstance(ponto.get("properties"), dict) else ""
            )
            break
    # PyDeck/st.pydeck_chart não expõe viewstate após pan/zoom.
    # Não enviar coordenadas inventadas para sincronização de PDF.
    return retorno
