"""Mapa PyDeck nativo do Módulo 8 (consulta operacional, somente leitura).

Não importa a página Streamlit nem abre a base cadastral. Recebe apenas os
resultados limitados/filtrados pelo M8 original. O desenho de polígonos
continua no Folium durante a migração controlada; a geometria resultante
é exibida aqui com suas consultas, recorte de rede e equipamentos.
"""
from __future__ import annotations

import base64
import math
from html import escape

import pandas as pd
import pydeck as pdk

from farol_pydeck_estilos import icone_svg


ESTILO_TERRITORIAL = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json"
MOTOR_PADRAO = "PyDeck"
MOTORES = ("PyDeck", "Folium")
PADRAO_CAMADAS = (
    "Matrículas consultadas", "Pontos P1, P2...", "Matrículas do polígono",
    "Poços / Ativos", "Loggers", "Raios de proximidade",
    "Limites dos bairros", "Áreas de influência",
    "Área desenhada", "Rede de água — recorte", "Rótulos",
)


def _seguro(valor):
    """Escapa textos recebidos de planilhas, KML e arquivos locais."""
    if valor is None:
        return ""
    return escape(str(valor), quote=True)[:260]


def _coordenadas(lat, lon):
    try:
        a, b = float(lat), float(lon)
        if all(math.isfinite(v) for v in (a, b)) and -90 <= a <= 90 and -180 <= b <= 180:
            return a, b
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _icone_svg_arquivo(cor, simbolo):
    """Pequeno marcador SVG vetorial: nenhum serviço de imagem externo."""
    path = (
        '<path d="M16 7l8 7v9H8v-9z" stroke="white" stroke-width="2" fill="none"/>'
        if simbolo == "casa" else
        '<circle cx="16" cy="16" r="8" stroke="white" stroke-width="3" fill="none"/>'
        '<path d="M16 4v5M16 23v5M4 16h5M23 16h5" stroke="white" stroke-width="2"/>'
    )
    raw = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="42" viewBox="0 0 32 42">'
        '<path d="M16 40C11 33 2 22 2 16a14 14 0 0 1 28 0c0 6-9 17-14 24z" '
        f'fill="{cor}" stroke="white" stroke-width="2"/>{path}</svg>'
    )
    data = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return {
        "url": "data:image/svg+xml;base64," + data,
        "width": 32, "height": 42, "anchorX": 16, "anchorY": 42,
    }


ICONE_MATRICULA = _icone_svg_arquivo("#159947", "casa")
ICONE_PESQUISA = _icone_svg_arquivo("#b91c1c", "ponto")
ICONE_ATIVO = icone_svg("poco")
ICONE_LOGGER = icone_svg("logger")


def _geojson_feicoes(bairros, influencias, area, rede):
    """Prepara GeoJSON por tipo; preserva furos e atributos da rede."""
    from shapely.geometry import mapping

    feicoes = {}
    def adicionar(nome, geometria, propriedades):
        feicoes.setdefault(nome, []).append({
            "type": "Feature",
            "geometry": geometria,
            "properties": propriedades,
        })

    for bairro in bairros or []:
        geometria = bairro.get("geometria_mapa") or bairro.get("geometria")
        if geometria is None or geometria.is_empty:
            continue
        titulo = _seguro(bairro.get("nome", "Bairro"))
        adicionar("Limites dos bairros", mapping(geometria), {
            "titulo": titulo, "detalhe": "Limite municipal de bairro",
            "cor_linha": [99, 135, 163, 210],
            "cor_preenchimento": [136, 184, 222, 11],
        })

    for influencia in influencias or []:
        geometria = influencia.get("geometria")
        if geometria is None or geometria.is_empty:
            continue
        adicionar("Áreas de influência", mapping(geometria), {
            "titulo": _seguro(influencia.get("nome", "Área de influência")),
            "detalhe": "Área de influência",
            "cor_linha": [152, 113, 178, 180],
            "cor_preenchimento": [152, 113, 178, 15],
        })

    if area is not None and not area.is_empty:
        adicionar("Área desenhada", mapping(area), {
            "titulo": "Área de consulta",
            "detalhe": "Polígono escolhido para matrículas e rede",
            "cor_linha": [8, 125, 140, 245],
            "cor_preenchimento": [34, 184, 184, 30],
        })

    if rede and rede.get("trechos"):
        # Os trechos são pré-recortados no servidor; preservar atributos
        # completos no GeoJSON para inspeção pelo clique e tabela existente.
        originais = rede.get("geojson", {}).get("features", [])
        feicoes["Rede de água — recorte"] = [
            {"type": "Feature", "geometry": f["geometry"],
             "properties": dict(f.get("properties") or {},
                                titulo=_seguro((f.get("properties") or {}).get("identificacao", "Trecho")),
                                detalhe="Trecho da rede de distribuição")}
            for f in originais
            if isinstance(f, dict) and f.get("geometry")
        ]
    return feicoes


def _zoom_limites(coords, *, max_zoom=17):
    """Calcula enquadramento apenas dos pontos da consulta, nunca dos cadastros inteiros."""
    if len(coords) <= 1:
        return float(max_zoom if coords else 12)
    latitudes = [p[0] for p in coords]
    longitudes = [p[1] for p in coords]
    lat_span = max(latitudes) - min(latitudes)
    lon_span = (max(longitudes) - min(longitudes)) * max(.2, math.cos(math.radians(sum(latitudes) / len(latitudes))))
    extensao = max(lat_span, lon_span)
    return float(max(3, min(max_zoom, math.log2(110 / max(extensao, .00015)))))


def _vista(clientes, pontos, area, foco_equipamentos):
    coords_pontos = [p for p in (_coordenadas(lat, lon) for lat, lon in pontos) if p]
    if coords_pontos:
        coords = coords_pontos
        zoom = _zoom_limites(coords, max_zoom=17)
    elif clientes is not None and not clientes.empty:
        coords = [p for linha in clientes.to_dict("records")
                  if (p := _coordenadas(linha.get("_lat"), linha.get("_lon"))) is not None]
        zoom = _zoom_limites(coords, max_zoom=16)
    elif area is not None:
        oeste, sul, leste, norte = area.bounds
        coords = [(sul, oeste), (norte, leste)]
        zoom = _zoom_limites(coords, max_zoom=17)
    elif foco_equipamentos:
        coords = [p for ativo in foco_equipamentos
                  if (p := _coordenadas(ativo.get("_lat"), ativo.get("_lon"))) is not None]
        zoom = _zoom_limites(coords, max_zoom=17)
    else:
        return (-5.089, -42.801, 12.0)
    if not coords:
        return (-5.089, -42.801, 12.0)
    return (sum(p[0] for p in coords) / len(coords),
            sum(p[1] for p in coords) / len(coords), zoom)


def _montar_pontos(clientes, ativos, pontos, matriculas_area, cotas, limite_equipamentos):
    icones = []
    etiquetas = []
    raios = []

    for indice, (lat, lon) in enumerate(pontos, 1):
        coord = _coordenadas(lat, lon)
        if coord is None:
            continue
        lat, lon = coord
        nome = f"P{indice}"
        cota = cotas.get((lat, lon))
        cota_txt = f" · Cota: {float(cota):.0f} m" if cota is not None and math.isfinite(float(cota)) else ""
        icones.append({
            "latitude": lat, "longitude": lon, "icone": ICONE_PESQUISA,
            "titulo": nome, "grupo": "Ponto pesquisado",
            "detalhe": f"{lat:.8f}, {lon:.8f}{cota_txt}",
            "tipo": "ponto", "identificacao": nome,
        })
        etiquetas.append({
            "latitude": lat, "longitude": lon, "rotulo": nome,
            "grupo": "Pontos P1, P2...", "cor": [185, 28, 28, 250],
        })

    consultadas = set()
    if clientes is not None and not clientes.empty:
        for linha in clientes.to_dict("records"):
            coord = _coordenadas(linha.get("_lat"), linha.get("_lon"))
            if coord is None:
                continue
            lat, lon = coord
            matricula = str(linha.get("NUM_LIGACAO") or "")
            consultadas.add((matricula, round(lat, 7), round(lon, 7)))
            cota = cotas.get((lat, lon))
            texto_cota = f"{float(cota):.0f} m" if cota is not None and math.isfinite(float(cota)) else ""
            icones.append({
                "latitude": lat, "longitude": lon, "icone": ICONE_MATRICULA,
                "titulo": _seguro("Matrícula " + matricula),
                "grupo": "Matrículas consultadas",
                "detalhe": _seguro(linha.get("END_LIGACAO", "")),
                "identificacao": _seguro(matricula),
                "bairro": _seguro(linha.get("BAIRRO", "")),
                "influencia": _seguro(linha.get("_influencia", "")),
                "cota": texto_cota,
            })
            etiquetas.append({
                "latitude": lat, "longitude": lon,
                "rotulo": _seguro(matricula + (f" • {texto_cota}" if texto_cota else "")),
                "grupo": "Matrículas consultadas",
                "cor": [21, 153, 71, 235],
            })

    if matriculas_area is not None and not matriculas_area.empty:
        for linha in matriculas_area.to_dict("records"):
            coord = _coordenadas(linha.get("_lat"), linha.get("_lon"))
            if coord is None:
                continue
            lat, lon = coord
            matricula = str(linha.get("NUM_LIGACAO") or "")
            if (matricula, round(lat, 7), round(lon, 7)) in consultadas:
                continue
            icones.append({
                "latitude": lat, "longitude": lon,
                "titulo": _seguro("Matrícula " + matricula),
                "grupo": "Matrículas do polígono",
                "detalhe": _seguro(linha.get("BAIRRO", "")),
                "identificacao": _seguro(matricula),
            })

    for tipo, grupo, icone in (
        ("Poço / Ativo", "Poços / Ativos", ICONE_ATIVO),
        ("Logger", "Loggers", ICONE_LOGGER),
    ):
        itens = [a for a in (ativos or []) if a.get("_tipo") == tipo]
        for i, ativo in enumerate(itens[:limite_equipamentos]):
            coord = _coordenadas(ativo.get("_lat"), ativo.get("_lon"))
            if coord is None:
                continue
            lat, lon = coord
            codigo = str(ativo.get("IDENTIFICACAO_ATIVO") or ativo.get("_nome") or "")
            cota = cotas.get((lat, lon))
            cota_txt = f"{float(cota):.0f} m" if cota is not None and math.isfinite(float(cota)) else ""
            icones.append({
                "latitude": lat, "longitude": lon, "icone": icone,
                "titulo": _seguro(codigo), "grupo": grupo,
                "detalhe": _seguro(ativo.get("_nome", "")),
                "identificacao": _seguro(codigo), "cota": cota_txt,
            })
            if i < 110 and codigo:
                etiquetas.append({
                    "latitude": lat, "longitude": lon,
                    "rotulo": _seguro(codigo[:36] + (f" • {cota_txt}" if cota_txt else "")),
                    "grupo": grupo, "cor": ([37, 99, 235, 245] if tipo == "Poço / Ativo"
                                              else [234, 136, 34, 245]),
                })
    return icones, etiquetas, raios


def preparar_mapa(
    clientes, ativos, raio, bairros, influencias, area,
    rede, cotas, rotulos=True, ponto_pesquisado=None,
    matriculas_area=None, foco_equipamentos=None,
    limite_equipamentos=350, camadas=None,
):
    """Constrói somente a cena PyDeck, sem desenhar ou modificar cadastros."""
    from shapely.geometry import mapping

    pontos = tuple(ponto_pesquisado or ())
    visiveis = set(PADRAO_CAMADAS if camadas is None else camadas)
    icon_items, textos, _ = _montar_pontos(
        clientes, ativos, pontos, matriculas_area, cotas, limite_equipamentos,
    )
    feicoes = _geojson_feicoes(bairros, influencias, area, rede)
    layers = []
    for nome in ("Limites dos bairros", "Áreas de influência", "Área desenhada"):
        if nome not in visiveis or not feicoes.get(nome):
            continue
        layers.append(pdk.Layer(
            "GeoJsonLayer",
            {"type": "FeatureCollection", "features": feicoes[nome]},
            id="m8_" + nome.replace(" ", "_"), pickable=True,
            stroked=True, filled=True,
            get_line_color="properties.cor_linha",
            get_fill_color="properties.cor_preenchimento",
            line_width_min_pixels=1.5,
        ))
    if "Rede de água — recorte" in visiveis and feicoes.get("Rede de água — recorte"):
        layers.append(pdk.Layer(
            "GeoJsonLayer",
            {"type": "FeatureCollection", "features": feicoes["Rede de água — recorte"]},
            id="m8_rede", pickable=True, stroked=True, filled=False,
            get_line_color=[8, 116, 188, 240],
            line_width_min_pixels=2.6,
        ))
    if "Raios de proximidade" in visiveis and clientes is not None and not clientes.empty:
        raios = []
        for linha in clientes.to_dict("records"):
            coord = _coordenadas(linha.get("_lat"), linha.get("_lon"))
            if coord:
                raios.append({
                    "latitude": coord[0], "longitude": coord[1],
                    "raio": float(raio), "cor": [57, 124, 186, 90],
                })
        if raios:
            layers.append(pdk.Layer(
                "ScatterplotLayer", raios, id="m8_raios",
                get_position="[longitude, latitude]", get_radius="raio",
                get_line_color="cor", stroked=True, filled=False,
                line_width_min_pixels=1, pickable=False,
            ))

    for grupo in ("Matrículas do polígono", "Matrículas consultadas",
                  "Poços / Ativos", "Loggers", "Pontos P1, P2..."):
        if grupo not in visiveis:
            continue
        if grupo == "Pontos P1, P2...":
            dados = [p for p in icon_items if p.get("tipo") == "ponto"]
        else:
            dados = [p for p in icon_items if p.get("grupo") == grupo]
        if not dados:
            continue
        if grupo == "Matrículas do polígono":
            # Centenas/milhares de pontos sem sprites HTML individuais.
            layers.append(pdk.Layer(
                "ScatterplotLayer", dados, id="m8_matriculas_area",
                get_position="[longitude, latitude]",
                get_fill_color=[78, 165, 235, 210], get_radius=28,
                radius_min_pixels=3, radius_max_pixels=7,
                pickable=True, auto_highlight=True,
            ))
        else:
            layers.append(pdk.Layer(
                "IconLayer", dados, id="m8_" + grupo.replace(" ", "_"),
                get_position="[longitude, latitude]", get_icon="icone",
                get_size=1, size_units="pixels", size_scale=25,
                size_min_pixels=19, size_max_pixels=28,
                billboard=True, pickable=True, auto_highlight=True,
            ))
    if rotulos and "Rótulos" in visiveis:
        textos_visiveis = [
            t for t in textos if t.get("grupo") in visiveis
        ]
        if textos_visiveis:
            layers.append(pdk.Layer(
                "TextLayer", textos_visiveis, id="m8_rotulos",
                get_position="[longitude, latitude]",
                get_text="rotulo", get_size=12,
                size_units="pixels", size_min_pixels=10, size_max_pixels=12,
                get_pixel_offset=[22, -12],
                get_color=[255, 255, 255, 255],
                background=True, get_background_color="cor",
                background_padding=[4, 2],
                font_weight=700, get_text_anchor=pdk.types.String("start"),
                pickable=False,
            ))

    lat, lon, zoom = _vista(clientes, pontos, area, foco_equipamentos)
    return pdk.Deck(
        layers=layers,
        initial_view_state=pdk.ViewState(latitude=lat, longitude=lon, zoom=zoom, pitch=0),
        map_style=ESTILO_TERRITORIAL,
        tooltip={
            "html": "<b>{titulo}</b><br/>{detalhe}<br/>{properties.titulo}",
            "style": {"backgroundColor": "#0f172a", "color": "#fff"},
        },
    )


def selecionado_no_mapa(estado):
    """Extrai o objeto clicado para inspeção sem gravar no servidor."""
    if estado is None:
        return None
    selection = estado.get("selection", {}) if isinstance(estado, dict) else getattr(estado, "selection", {})
    objs = selection.get("objects", {}) if isinstance(selection, dict) else getattr(selection, "objects", {})
    for dados in objs.values():
        if not dados:
            continue
        item = dados[0]
        if not isinstance(item, dict):
            continue
        props = item.get("properties") if item.get("type") == "Feature" else item
        if not isinstance(props, dict):
            continue
        return {
            "titulo": str(props.get("titulo") or props.get("identificacao") or "Elemento"),
            "grupo": str(props.get("grupo") or ("Rede" if "trecho_atual" in props else "Camada")),
            "detalhe": str(props.get("detalhe") or ""),
            "atributos": {str(k): str(v) for k, v in props.items()
                         if k not in {"icone", "cor_linha", "cor_preenchimento"}
                         and not isinstance(v, (dict, list))},
        }
    return None
