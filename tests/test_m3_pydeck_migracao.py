"""Regressões da migração controlada PyDeck/Folium do Módulo 3.

Os testes não acessam planilhas, Supabase, cadastros privados nem usuários.
"""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

import pandas as pd

from farol_m3_pydeck_integracao import (
    MOTOR_PADRAO, MOTORES_DISPONIVEIS, _latitude_longitude,
    preparar_mapa_pydeck, interpretar_selecao_pydeck,
)

ROOT = Path(__file__).resolve().parents[1]
PAGINA_M3 = ROOT / "pages" / "3_Farol_Operacional.py"
LAB = ROOT / "laboratorio" / "farol_pydeck_m3_completo.py"


class TesteMigracaoControladaM3(unittest.TestCase):
    def test_motor_padrao_e_botao_folium_na_producao(self):
        codigo = PAGINA_M3.read_text(encoding="utf-8")
        ast.parse(codigo)
        self.assertEqual(MOTOR_PADRAO, "PyDeck")
        self.assertEqual(MOTORES_DISPONIVEIS, ("PyDeck", "Folium"))
        self.assertIn('motor_mapa = st.radio(', codigo)
        self.assertIn('options=("PyDeck", "Folium")', codigo)
        self.assertIn('index=0, horizontal=True,', codigo)
        self.assertIn('key="farol_m3_motor_mapa"', codigo)
        self.assertIn('if motor_mapa == "Folium":', codigo)
        self.assertIn('if not usar_folium_neste_ciclo:', codigo)
        self.assertIn('if usar_folium_neste_ciclo:', codigo)
        self.assertIn('estado_mapa = st_folium(', codigo)
        self.assertIn('estado_pydeck = exibir_mapa_pydeck_producao(', codigo)
        self.assertIn('logging.exception("Erro do PyDeck no Módulo 3; mantendo Folium")', codigo)

    def test_escrita_permissoes_importacao_e_pdfs_preservados(self):
        codigo = PAGINA_M3.read_text(encoding="utf-8")
        arvore = ast.parse(codigo)
        funcoes = {
            n.name for n in ast.walk(arvore)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertIn('from streamlit_folium import st_folium', codigo)
        self.assertIn('PODE_EDITAR_FAROL = pode_executar_acao("3", "editar")', codigo)
        self.assertIn('modal_importacao()', codigo)
        self.assertIn('registrar_correcao(', codigo)
        self.assertIn('popup_acompanhamento_farol(', codigo)
        self.assertIn('gerar_pdf_concentracao', funcoes)
        self.assertIn('exibir_relatorio_concentracao', funcoes)
        self.assertIn('if motor_mapa == "Folium":\n        sincronizar_mapa_pdf = st.checkbox(', codigo)
        self.assertIn('sincronizar_mapa_pdf = False', codigo)
        # Jamais substituir aplicação real pelo laboratório read-only.
        self.assertNotIn('runpy.run_path(', codigo)
        self.assertNotIn('PODE_EDITAR_FAROL = False', codigo)
        self.assertIn('PODE_EDITAR_FAROL = False', LAB.read_text("utf-8"))

    def test_botao_concentracao_enquadra_nos_dois_motores(self):
        codigo = PAGINA_M3.read_text("utf-8")
        trecho = codigo[codigo.index('if motor_mapa == "PyDeck":\n                                rotulo_foco'):]
        trecho = trecho[:trecho.index("# Evita criar vários st.dataframe")]
        self.assertIn("📌 Selecionar concentração no mapa contínuo", trecho)
        self.assertIn("📌 Reenquadrar concentração no mapa", trecho)
        self.assertIn('disabled=mapa_ativo and motor_mapa == "Folium"', trecho)
        self.assertIn('st.session_state["farol_m3_pydeck_codigo_foco"] = codigo_texto', trecho)
        self.assertIn('st.session_state["farol_m3_pydeck_versao_foco"] = (', trecho)
        self.assertIn('st.session_state.pop("farol_v2_os_raio_aberto", None)', trecho)

    def test_mapa_webgl_manifesta_camadas_e_destaque_da_os(self):
        os_data = pd.DataFrame([
            {"Nº da O.S": "111", "Latitude": -5.09, "Longitude": -42.8,
             "Cidade": "Teresina", "Bairro": "Centro", "Matrícula": "123",
             "Status OS": "Aberta", "Serviço Executado": "Falta de água"},
        ])
        concent = pd.DataFrame([{
            "ID_CONCENTRACAO": "THE C001", "LATITUDE": -5.0902,
            "LONGITUDE": -42.8002, "QTD_OS": 1,
            "QTD_MATRICULAS": 1, "BAIRROS": "Centro",
        }])
        vazios = pd.DataFrame()
        mapa = preparar_mapa_pydeck(
            [], os_data, vazios, vazios, concent, vazios, [],
            500, 750, os_em_analise=os_data.iloc[0],
            codigo_foco="THE C001",
        )
        self.assertAlmostEqual(mapa.location[0], -5.0902)
        self.assertAlmostEqual(mapa.location[1], -42.8002)
        self.assertEqual(mapa.options["zoom"], 15)
        self.assertTrue(any(r.get("grupo") == "Raio da O.S." for r in mapa.raios))
        self.assertTrue(any(p.get("camada") == "O.S. em análise" for p in mapa.pontos))
        self.assertTrue(any(p.get("camada") == "Concentrações" for p in mapa.pontos))
        self.assertIn("IconLayer", mapa.montar().to_json())

    def test_mapa_sem_os_e_os_sem_coordenadas(self):
        vazios = pd.DataFrame()
        mapa = preparar_mapa_pydeck(
            [], vazios, vazios, vazios, vazios, vazios, [], 500, 750
        )
        self.assertEqual(len(mapa.raios), 0)
        self.assertIsNone(_latitude_longitude({"Latitude": None, "Longitude": 0}))
        self.assertEqual(_latitude_longitude({"Latitude": -5.09, "Longitude": -42.8}), (-5.09, -42.8))

    def test_cliques_por_codigo_protocolo_e_ativo_sem_heuristica(self):
        def estado(camada, **dados):
            return {"objeto_selecionado": dict(dados, camada=camada), "tipo_objeto": camada}
        validos = {"THE C001"}
        resultado = interpretar_selecao_pydeck(
            estado("Concentrações", codigo_concentracao="THE C001",
                   latitude=-5.09, longitude=-42.8), validos
        )
        self.assertEqual(resultado["tipo"], "concentracao")
        self.assertEqual(resultado["codigo"], "THE C001")
        self.assertIsNone(interpretar_selecao_pydeck(
            estado("Concentrações", codigo_concentracao="THE C999"), validos
        ))
        os_sel = interpretar_selecao_pydeck(
            estado("O.S.", numero_os="111", latitude=-5.09, longitude=-42.8), validos
        )
        self.assertEqual(os_sel["numero"], "111")
        self.assertEqual(os_sel["token"][3:], (-5.09, -42.8))
        ativo = interpretar_selecao_pydeck(
            estado("Logger", titulo="LOGGER-1", detalhe="15 mca"), validos
        )
        self.assertEqual(ativo["tipo"], "elemento")
        self.assertIsNone(interpretar_selecao_pydeck({}, validos))


if __name__ == "__main__":
    unittest.main()
