"""Testes do seletor de coordenadas livre, isolado do Farol de produção."""
from __future__ import annotations

import math
from pathlib import Path
import shutil
import subprocess
import unittest

from farol_pydeck_seletor_coordenadas import (
    JS, HTML, CSS, selecionar_coordenadas, validar_clique_mapa,
)

ROOT = Path(__file__).resolve().parents[1]


class TesteSeletorCliquePyDeck(unittest.TestCase):
    def test_clique_em_area_livre_retorna_latitude_e_longitude(self):
        evento = {
            "lat": -5.0912345678, "lng": -42.812345678,
            "nonce": "clique-1",
            "view": {"latitude": -5.09, "longitude": -42.80, "zoom": 16},
        }
        capturado = validar_clique_mapa(evento)
        self.assertEqual(capturado["lat"], -5.0912346)
        self.assertEqual(capturado["lng"], -42.8123457)
        self.assertEqual(capturado["nonce"], "clique-1")
        self.assertEqual(capturado["view"]["zoom"], 16)

    def test_rejeita_coordenadas_invalidas_e_eventos_sem_identificacao(self):
        exemplos = [
            None, "", {"lat": -5, "lng": -42},
            {"lat": "NaN", "lng": -42, "nonce": "x"},
            {"lat": -95, "lng": -42, "nonce": "x"},
            {"lat": -5, "lng": 181, "nonce": "x"},
            {"lat": 0, "lng": -42, "nonce": "x"},
            {"lat": -5, "lng": 0, "nonce": "x"},
        ]
        for evento in exemplos:
            with self.subTest(evento=evento):
                self.assertIsNone(validar_clique_mapa(evento))

    def test_camera_malformada_e_ignorada_sem_perder_o_clique(self):
        evento = {
            "lat": -5.10, "lng": -42.8, "nonce": "x",
            "view": {"latitude": -500, "longitude": -42, "zoom": float("nan")},
        }
        self.assertIsNone(validar_clique_mapa(evento)["view"])

    def test_frontend_escuta_clique_no_fundo_e_nao_emite_cada_pan(self):
        self.assertIn("new deck.Deck({", JS)
        self.assertIn("onClick: info =>", JS)
        self.assertIn("instance.getViewports()[0]", JS)
        self.assertIn('setStateValue("picked",', JS)
        self.assertIn("onViewStateChange:", JS)
        self.assertEqual(JS.count('setStateValue("picked",'), 1)
        self.assertIn("renderSubLayers:", JS)
        self.assertIn("deck.TileLayer(", JS)
        self.assertIn("deck.BitmapLayer(", JS)
        self.assertIn("deck.gl@8.9.36", JS)
        self.assertIn("Mapa para escolher coordenadas", HTML)
        self.assertIn("height: 330px", CSS)

    def test_componente_nao_escreve_em_fontes_de_producao(self):
        fonte = (ROOT / "farol_pydeck_seletor_coordenadas.py").read_text("utf-8")
        laboratorio = (ROOT / "laboratorio" / "farol_pydeck_m3_completo.py").read_text("utf-8")
        self.assertNotIn("registrar_correcao(", fonte)
        self.assertNotIn("aba.clear(", fonte)
        self.assertNotIn("aba.update(", fonte)
        self.assertNotIn("obter_planilha(", fonte)
        self.assertIn("from farol_pydeck_seletor_coordenadas import selecionar_coordenadas", laboratorio)
        self.assertIn("clique_deck = selecionar_coordenadas(", laboratorio)
        self.assertIn("clique_deck[\"nonce\"]", laboratorio)
        self.assertIn('st.session_state["farol_pydeck_lab_coord_sim_previa"] = (', laboratorio)
        self.assertIn("PODE_EDITAR_FAROL = False", laboratorio)

    @unittest.skipUnless(shutil.which("node"), "Node.js indisponível para verificação sintática")
    def test_javascript_compila_como_modulo(self):
        checked = subprocess.run(
            ["node", "--check", "--input-type=module"],
            input=JS, text=True, capture_output=True, check=False,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)


if __name__ == "__main__":
    unittest.main()
