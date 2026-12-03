"""Testes da migração controlada PyDeck do Módulo 8, sem ler dados privados."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

import pandas as pd
from shapely.geometry import Polygon, box

from m8_pydeck_mapa import (
    MOTOR_PADRAO, MOTORES, PADRAO_CAMADAS,
    _geojson_feicoes, _vista, preparar_mapa, selecionado_no_mapa,
)

RAIZ = Path(__file__).resolve().parents[1]
PAGINA = RAIZ / "pages" / "8_Consulta_Operacional.py"


def bases():
    clientes = pd.DataFrame([{
        "NUM_LIGACAO": "0012345", "_lat": -5.09, "_lon": -42.80,
        "BAIRRO": "Centro", "END_LIGACAO": "Rua A",
        "_influencia": "Área Norte",
    }])
    area = box(-42.8005, -5.0905, -42.7995, -5.0895)
    clientes_area = pd.DataFrame([
        {"NUM_LIGACAO": "0012345", "_lat": -5.09, "_lon": -42.80, "BAIRRO": "Centro"},
        {"NUM_LIGACAO": "0012346", "_lat": -5.0901, "_lon": -42.8001, "BAIRRO": "Centro"},
    ])
    ativos = [
        {"_tipo": "Poço / Ativo", "_lat": -5.0901, "_lon": -42.8001,
         "IDENTIFICACAO_ATIVO": "PL-001", "_nome": "Poço Centro"},
        {"_tipo": "Logger", "_lat": -5.0902, "_lon": -42.8002,
         "IDENTIFICACAO_ATIVO": "FFDA78", "_nome": "Rua A"},
    ]
    geom_bairro = Polygon(
        [(-42.81, -5.1), (-42.79, -5.1), (-42.79, -5.08), (-42.81, -5.08)],
        holes=[[(-42.805, -5.095), (-42.802, -5.095),
                (-42.802, -5.092), (-42.805, -5.092)]],
    )
    bairros = [{"nome": "Centro", "geometria": geom_bairro}]
    influencias = [{"nome": "Área Norte", "geometria": geom_bairro}]
    rede = {
        "trechos": 1,
        "geojson": {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "geometry": {"type": "LineString",
                             "coordinates": [[-42.801, -5.09], [-42.799, -5.09]]},
                "properties": {
                    "identificacao": "GID 123",
                    "trecho_atual": "ABC",
                    "diametro_nominal": "75",
                    "material": "PVC",
                },
            }],
        },
    }
    return clientes, clientes_area, ativos, bairros, influencias, area, rede


class TesteM8PyDeck(unittest.TestCase):
    def test_pydeck_padrao_folium_disponivel_e_tela_somente_leitura(self):
        codigo = PAGINA.read_text("utf-8")
        ast.parse(codigo)
        self.assertEqual(MOTOR_PADRAO, "PyDeck")
        self.assertEqual(MOTORES, ("PyDeck", "Folium"))
        self.assertIn('motor_mapa = st.radio(', codigo)
        self.assertIn('"m8_motor_mapa"', codigo)
        self.assertIn('if not usar_folium:', codigo)
        self.assertIn('if usar_folium:', codigo)
        self.assertIn('st.pydeck_chart(', codigo)
        self.assertIn('retorno = st_folium(', codigo)
        self.assertIn('nova_area = _m8_area_desenhada(retorno.get("all_drawings") or [])', codigo)
        self.assertIn('st.session_state["m8_integrado_area"] = novo_wkb', codigo)
        self.assertIn('on_click=lambda: st.session_state.update({"m8_motor_mapa": "Folium"})', codigo)
        self.assertIn('on_click=lambda: st.session_state.update({"m8_motor_mapa": "PyDeck"})', codigo)
        self.assertIn("selecionado_no_mapa(estado_deck)", codigo)
        self.assertIn("_m8_matriculas_mais_proximas(", codigo)
        self.assertIn("Exportar matrículas do polígono (CSV)", codigo)

    def test_simulacao_completa_camada_rede_ativos_area_pesquisa(self):
        clientes, cadastro_area, ativos, bairros, influencias, area, rede = bases()
        mapa = preparar_mapa(
            clientes, ativos, 750, bairros, influencias, area, rede, {},
            rotulos=True, ponto_pesquisado=[(-5.09, -42.8), (-5.091, -42.801)],
            matriculas_area=cadastro_area, foco_equipamentos=ativos,
        )
        json_deck = mapa.to_json()
        self.assertIn("GeoJsonLayer", json_deck)
        self.assertIn("ScatterplotLayer", json_deck)
        self.assertIn("IconLayer", json_deck)
        self.assertIn("TextLayer", json_deck)
        self.assertIn("0012345", json_deck)
        self.assertIn("0012346", json_deck)
        self.assertIn("PL-001", json_deck)
        self.assertIn("FFDA78", json_deck)
        self.assertIn("GID 123", json_deck)
        self.assertIn("P1", json_deck)
        self.assertIn("P2", json_deck)
        self.assertIn("m8_rede", json_deck)
        self.assertIn("m8_raios", json_deck)

    def test_preserva_buracos_poligonos_e_atributos_rede(self):
        _, _, _, bairros, influencias, area, rede = bases()
        geo = _geojson_feicoes(bairros, influencias, area, rede)
        geom = geo["Limites dos bairros"][0]["geometry"]
        self.assertEqual(geom["type"], "Polygon")
        self.assertEqual(len(geom["coordinates"]), 2)  # Anel interno preservado.
        self.assertEqual(geo["Rede de água — recorte"][0]["properties"]["diametro_nominal"], "75")
        self.assertIn("Área desenhada", geo)
        self.assertIn("Áreas de influência", geo)

    def test_camadas_independentes_e_limite_ativos(self):
        clientes, area_pontos, ativos, bairros, influencias, area, rede = bases()
        mapa = preparar_mapa(
            clientes, ativos, 750, bairros, influencias, area, rede, {},
            rotulos=False, matriculas_area=area_pontos,
            camadas=["Matrículas consultadas", "Poços / Ativos"],
            limite_equipamentos=1,
        )
        s = mapa.to_json()
        self.assertIn("0012345", s)
        self.assertIn("PL-001", s)
        self.assertNotIn("GID 123", s)
        self.assertNotIn("FFDA78", s)
        self.assertNotIn("TextLayer", s)
        self.assertNotIn("Matrículas do polígono", s)

    def test_foco_coordenadas_prioritario_e_area_sem_matricula(self):
        clientes, _, ativos, bairros, influencias, area, rede = bases()
        lat, lon, zoom = _vista(clientes, [(-5.14, -42.78)], area, ativos)
        self.assertAlmostEqual(lat, -5.14)
        self.assertAlmostEqual(lon, -42.78)
        self.assertEqual(zoom, 17)
        vazio = pd.DataFrame()
        lat2, lon2, zoom2 = _vista(vazio, [], area, [])
        self.assertAlmostEqual(lat2, area.centroid.y)
        self.assertAlmostEqual(lon2, area.centroid.x)
        self.assertLessEqual(zoom2, 17)
        sem_busca = preparar_mapa(vazio, [], 750, [], [], None, None, {})
        self.assertIsNotNone(sem_busca.to_json())

    def test_clique_geojson_e_ponto_exibe_atributos(self):
        class Estado:
            selection = {"objects": {"m8_rede": [{
                "type": "Feature",
                "properties": {
                    "identificacao": "GID 123",
                    "trecho_atual": "ABC",
                    "material": "PVC",
                },
            }]}}
        selecao = selecionado_no_mapa(Estado())
        self.assertEqual(selecao["titulo"], "GID 123")
        self.assertEqual(selecao["grupo"], "Rede")
        self.assertEqual(selecao["atributos"]["material"], "PVC")
        self.assertIsNone(selecionado_no_mapa(None))
        ponto = selecionado_no_mapa({"selection": {"objects": {"m8_pontos": [
            {"titulo": "P1", "grupo": "Ponto pesquisado", "detalhe": "-5.1, -42.8"}
        ]}}})
        self.assertEqual(ponto["titulo"], "P1")


if __name__ == "__main__":
    unittest.main()
