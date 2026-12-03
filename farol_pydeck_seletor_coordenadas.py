"""Seletor cartográfico deck.gl com clique livre para o Farol PyDeck.

Componente Streamlit v2: devolve somente coordenadas clicadas e o viewport.
Não lê ou escreve planilhas, fichas, Supabase nem faz autenticação própria.
Usado apenas no diálogo de simulação do Ambiente de Teste.
"""
from __future__ import annotations

import hashlib
import math

import streamlit as st

HTML = """
<div class="farol-seletor-coordenadas">
    <div class="farol-seletor-mapa" aria-label="Mapa para escolher coordenadas"></div>
    <div class="farol-seletor-legenda">
        <span><i class="farol-seletor-ponto original"></i> Posição importada</span>
        <span><i class="farol-seletor-ponto candidato"></i> Posição proposta</span>
        <span class="farol-seletor-estado">Clique para marcar uma posição</span>
    </div>
</div>
"""

CSS = """
.farol-seletor-coordenadas {
    display: flex; flex-direction: column; width: 100%; min-width: 0;
    overflow: hidden; border: 1px solid #cbd5e1; border-radius: 9px;
    background: #fff; color: #334155;
}
.farol-seletor-mapa { position: relative; width: 100%; height: 330px; cursor: crosshair; }
.farol-seletor-mapa canvas { cursor: crosshair !important; }
.farol-seletor-legenda {
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px 15px;
    min-height: 38px; padding: 7px 10px; font: 12px sans-serif;
}
.farol-seletor-ponto {
    display: inline-block; width: 10px; height: 10px; border-radius: 50%;
    margin-right: 4px; vertical-align: middle;
}
.farol-seletor-ponto.original { background: #2563eb; }
.farol-seletor-ponto.candidato { background: #ea580c; }
.farol-seletor-estado { margin-left: auto; color: #64748b; }
"""

# O bundle é carregado só quando o seletor é aberto. Versão fixa.
# deck.gl executa onClick mesmo no fundo sem nenhum marcador "pickable".
JS = r"""
export default function ({ parentElement, data, setStateValue }) {
    const root = parentElement.querySelector(".farol-seletor-coordenadas");
    const host = root.querySelector(".farol-seletor-mapa");
    const state = root.querySelector(".farol-seletor-estado");
    let stopped = false;
    let instance = null;

    function loadDeck() {
        if (window.deck && window.deck.Deck) return Promise.resolve(window.deck);
        if (!window.__farolDeckSelectorLibrary) {
            window.__farolDeckSelectorLibrary = new Promise((resolve, reject) => {
                const script = document.createElement("script");
                script.src = "https://unpkg.com/deck.gl@8.9.36/dist.min.js";
                script.onload = () => {
                    if (window.deck && window.deck.Deck) resolve(window.deck);
                    else reject(new Error("Biblioteca WebGL indisponível"));
                };
                script.onerror = () => reject(new Error("Falha no carregamento do mapa"));
                document.head.appendChild(script);
            }).catch(error => {
                window.__farolDeckSelectorLibrary = null;
                throw error;
            });
        }
        return window.__farolDeckSelectorLibrary;
    }

    const valid = ([lng, lat]) => Number.isFinite(lng) && Number.isFinite(lat)
        && Math.abs(lat) <= 90 && Math.abs(lng) <= 180
        && lat !== 0 && lng !== 0;
    const fromData = (value) => {
        if (!Array.isArray(value) || value.length !== 2) return null;
        const point = [Number(value[1]), Number(value[0])];
        return valid(point) ? point : null;
    };

    loadDeck().then(deck => {
        if (stopped) return;
        const initial = data.view || {
            latitude: Number(data.latitude),
            longitude: Number(data.longitude),
            zoom: Number(data.zoom || 15),
        };
        let view = {
            latitude: Number(initial.latitude),
            longitude: Number(initial.longitude),
            zoom: Number(initial.zoom),
            pitch: 0, bearing: 0
        };
        const markers = [];
        const original = fromData(data.original);
        const selected = fromData(data.selected);
        if (original) markers.push({
            name: "Posição importada", position: original, color: [37, 99, 235, 240]
        });
        if (selected) markers.push({
            name: "Posição proposta", position: selected, color: [234, 88, 12, 245]
        });

        const tiles = new deck.TileLayer({
            id: "farol-seletor-tiles",
            data: "https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
            minZoom: 0, maxZoom: 19, tileSize: 256,
            renderSubLayers: props => {
                const bbox = props.tile.boundingBox;
                return new deck.BitmapLayer(props, {
                    data: null,
                    image: props.data,
                    bounds: [
                        bbox[0][0], bbox[0][1], bbox[1][0], bbox[1][1]
                    ]
                });
            }
        });
        const points = new deck.ScatterplotLayer({
            id: "farol-seletor-pontos",
            data: markers, pickable: false,
            getPosition: d => d.position, getFillColor: d => d.color,
            getRadius: 24, radiusMinPixels: 8, radiusMaxPixels: 13,
            getLineColor: [255, 255, 255, 240], stroked: true,
            lineWidthMinPixels: 2
        });

        instance = new deck.Deck({
            parent: host, width: "100%", height: "100%",
            controller: true, initialViewState: view,
            layers: [tiles, points],
            onViewStateChange: ({viewState}) => {
                view = viewState;
                return viewState;
            },
            onClick: info => {
                let coords = info && info.coordinate;
                if ((!coords || coords.length < 2) && instance && info) {
                    const viewport = instance.getViewports()[0];
                    coords = viewport && viewport.unproject([info.x, info.y]);
                }
                if (!coords || !valid([Number(coords[0]), Number(coords[1])])) return;
                const lng = Number(Number(coords[0]).toFixed(7));
                const lat = Number(Number(coords[1]).toFixed(7));
                const current = {
                    latitude: Number(view.latitude),
                    longitude: Number(view.longitude),
                    zoom: Number(view.zoom)
                };
                state.textContent = lat.toFixed(7) + ", " + lng.toFixed(7);
                setStateValue("picked", {
                    lat, lng, view: current,
                    nonce: String(Date.now()) + "-" + Math.random().toString(36).slice(2)
                });
            }
        });
        state.textContent = "Arraste para navegar; clique no local desejado";
    }).catch(error => {
        if (!stopped) state.textContent =
            "Mapa indisponível: use os campos de coordenadas abaixo.";
        console.warn("Seletor deck.gl do Farol:", error);
    });
    return () => {
        stopped = true;
        if (instance) instance.finalize();
    };
}
"""


def validar_clique_mapa(valor):
    """Sanitiza evento do navegador antes de alimentar campos de coordenadas."""
    if not isinstance(valor, dict) or not valor.get("nonce"):
        return None
    try:
        lat = float(valor.get("lat"))
        lon = float(valor.get("lng"))
    except (ValueError, TypeError):
        return None
    if (not math.isfinite(lat) or not math.isfinite(lon)
            or lat == 0 or lon == 0 or abs(lat) > 90 or abs(lon) > 180):
        return None
    camera = valor.get("view")
    view = None
    if isinstance(camera, dict):
        try:
            lat_view = float(camera["latitude"])
            lon_view = float(camera["longitude"])
            zoom = float(camera["zoom"])
        except (ValueError, TypeError, KeyError):
            pass
        else:
            if (math.isfinite(lat_view) and math.isfinite(lon_view)
                    and math.isfinite(zoom) and abs(lat_view) <= 85
                    and abs(lon_view) <= 180 and 0 <= zoom <= 22):
                view = {"latitude": lat_view, "longitude": lon_view, "zoom": zoom}
    return {
        "lat": round(lat, 7), "lng": round(lon, 7),
        "nonce": str(valor["nonce"])[:100], "view": view,
    }


def selecionar_coordenadas(*, chave_os, latitude, longitude,
                          original=None, selecionada=None, viewport=None):
    """Monta mapa WebGL somente no diálogo, sem qualquer operação de escrita."""
    componente = st.components.v2.component(
        name="farol_pydeck_seletor_coordenadas_v1",
        html=HTML, css=CSS, js=JS,
    )
    chave = hashlib.sha256(str(chave_os).encode("utf-8")).hexdigest()[:16]
    resultado = componente(
        key="farol_pydeck_coord_click_" + chave,
        data={
            "latitude": float(latitude), "longitude": float(longitude),
            "zoom": 15 if original else 10,
            "original": list(original) if original else None,
            "selected": list(selecionada) if selecionada else None,
            "view": viewport,
        },
        on_picked_change=lambda: None,
    )
    return validar_clique_mapa(getattr(resultado, "picked", None))
