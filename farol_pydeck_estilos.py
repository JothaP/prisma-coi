"""Símbolos vetoriais originais para o mapa WebGL do Farol de Teste.

Reproduzem a semântica do M3: concentração em roxo com bandeira,
poço/ativo azul com gota e logger laranja com sinal. O.S. mantém
círculos azuis/laranja de alto desempenho, sem IconLayer por O.S.
"""
from __future__ import annotations

import base64
from functools import lru_cache


CORES = {
    "concentracao": "#7536bb",
    "poco": "#258bc1",
    "logger": "#ef8d24",
    "os_em_analise": "#0f766e",
}


@lru_cache(maxsize=8)
def icone_svg(tipo):
    """Ícone de pin vetorial hospedado inline, sem dependência de imagens remotas."""
    if tipo not in CORES:
        raise ValueError(f"Tipo de ícone não autorizado: {tipo}")
    simbolos = {
        "concentracao": (
            '<path d="M16 13v25" fill="none" stroke="white" stroke-width="3" stroke-linecap="round"/>'
            '<path d="M18 13L31 16.5 18 22v-9z" fill="white"/>'
        ),
        "poco": (
            '<path d="M22 12c-4.7 7-9.2 10.5-9.2 16a9.2 9.2 0 0 0 18.4 0'
            'c0-5.5-4.5-9-9.2-16z" fill="white"/>'
        ),
        "logger": (
            '<rect x="13" y="25" width="4" height="9" rx="1" fill="white"/>'
            '<rect x="20" y="19" width="4" height="15" rx="1" fill="white"/>'
            '<rect x="27" y="14" width="4" height="20" rx="1" fill="white"/>'
        ),
        "os_em_analise": (
            '<path d="M22 11v24M10 23h24" stroke="white" stroke-width="3" stroke-linecap="round"/>'
            '<circle cx="22" cy="23" r="7" stroke="white" stroke-width="2" fill="none"/>'
        ),
    }
    # Proporções próximas às bandeiras e ícones do Folium original.
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 54" '
        'width="44" height="54">'
        '<path d="M22 2C10.4 2 2 10.4 2 21.7c0 12.2 20 29.6 20 29.6'
        's20-17.4 20-29.6C42 10.4 33.6 2 22 2z" '
        f'fill="{CORES[tipo]}" stroke="white" stroke-width="2.7"/>'
        '<circle cx="22" cy="22" r="14" fill="#ffffff" opacity=".13"/>'
        + simbolos[tipo]
        + '</svg>'
    )
    return {
        "url": "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii"),
        "width": 44, "height": 54, "anchorX": 22, "anchorY": 54,
    }
