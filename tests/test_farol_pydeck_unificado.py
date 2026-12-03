"""Regressões do mapa contínuo PyDeck (somente Ambiente de Teste)."""
from __future__ import annotations

import ast
import base64
from pathlib import Path
import unittest

import pandas as pd

from farol_pydeck_estilos import icone_svg
from farol_pydeck_nativo import criar_mapa

ROOT = Path(__file__).resolve().parents[1]


class TesteMapaUnificado(unittest.TestCase):
    def test_um_so_mapa_com_foco_ao_clicar_icone_concentracao(self):
        fonte = (ROOT / "laboratorio/farol_pydeck_m3_completo.py").read_text("utf-8")
        inicio = fonte.index('        col_mapa_farol, col_acionamentos_farol = st.columns(')
        fim = fonte.index('        _inicio_painel_acionamentos = tempo_execucao.perf_counter()', inicio)
        bloco = fonte[inicio:fim]
        self.assertIn('key="farol_pydeck_lab_mapa_unificado"', bloco)
        self.assertEqual(bloco.count("estado_mapa = st_folium("), 1)
        self.assertIn("bairros_panorama, analise, df_pocos, df_loggers", bloco)
        self.assertIn("concentracoes, proximidades,", bloco)
        self.assertIn("eventos_mapeados=eventos_panorama", bloco)
        self.assertNotIn("fit_bounds(", bloco)
        self.assertNotIn("mapa.location =", bloco)
        self.assertNotIn("zoom_start=", bloco)
        self.assertNotIn("criar_mapa_panorama_v2(", bloco)
        self.assertNotIn("key=\"farol_pydeck_lab_v2_mapa_detalhe\"", bloco)
        self.assertNotIn("Voltar ao panorama", bloco)
        self.assertIn("a mesma cena PyDeck é preservada", bloco)
        self.assertIn("selecionada = str(st.session_state.get(", bloco)
        self.assertIn('st.session_state["farol_pydeck_lab_v2_os_raio_aberto"] = chave_nova', bloco)
        self.assertIn('st.session_state["farol_pydeck_lab_mapa_unificado_ativar_raio_os"] = True', bloco)
        self.assertIn("versao_foco=st.session_state.get(", bloco)
        self.assertIn('"farol_pydeck_lab_foco_icone_versao"', bloco)
        self.assertIn("if focar_concentracao(mapa, concentracoes, codigo, zoom=15):", bloco)
        self.assertIn('"farol_pydeck_lab_foco_icone_concentracao"', bloco)
        self.assertIn('st.session_state.pop(\n                                "farol_pydeck_lab_ultima_selecao_mapa", None', bloco)
        self.assertIn("st.rerun()", bloco)
        # Tanto o ícone quanto o botão das fichas solicitam o mesmo foco.
        detalhe = fonte[fonte.index('"📌 Selecionar concentração no mapa contínuo"'):]
        trecho_botao = detalhe[:detalhe.index("# Evita criar vários st.dataframe")]
        self.assertIn('"📌 Reenquadrar concentração no mapa"', trecho_botao)
        self.assertIn("if focar_concentracao(", trecho_botao)
        self.assertIn("mapa, concentracoes, codigo_texto, zoom=15", trecho_botao)
        self.assertIn(
            'st.session_state["farol_pydeck_lab_foco_icone_concentracao"] = codigo_texto',
            trecho_botao,
        )
        self.assertIn(
            'st.session_state["farol_pydeck_lab_foco_icone_versao"] = (',
            trecho_botao,
        )
        self.assertNotIn("disabled=mapa_ativo", trecho_botao)
        # A ficha de acompanhamento não reposiciona a câmera.
        self.assertNotIn("focar_concentracao(", fonte[
            fonte.index("popup_acompanhamento_farol(\n                                    contexto_popup"): 
            fonte.index('"📌 Selecionar concentração no mapa contínuo"')
        ])
        ast.parse(fonte)

    def test_dados_do_modulo_3_continuam_independentes(self):
        lab = (ROOT / "laboratorio/farol_pydeck_m3_completo.py").read_text("utf-8")
        original = (ROOT / "pages/3_Farol_Operacional.py").read_text("utf-8")
        self.assertIn("PODE_EDITAR_FAROL = False", lab)
        self.assertIn("return _cliente_sheets_readonly()", lab)
        self.assertIn("PODE_EDITAR_FAROL = pode_executar_acao", original)
        self.assertIn("from streamlit_folium import st_folium", original)
        self.assertNotIn("from farol_pydeck_nativo import", original)
        self.assertIn("criar_mapa = criar_mapa_nativo_pydeck", lab)
        self.assertIn("sincronizar_mapa_pdf = False", lab)

    def test_icones_originais_sem_servidores_externos(self):
        for nome in ("concentracao", "poco", "logger", "os_em_analise"):
            icone = icone_svg(nome)
            self.assertTrue(icone["url"].startswith("data:image/svg+xml;base64,"))
            svg = base64.b64decode(icone["url"].split(",", 1)[1])
            self.assertIn(b"<svg", svg)
            self.assertIn(b"</svg>", svg)
            self.assertEqual(icone["anchorX"], 22)
            self.assertEqual(icone["anchorY"], 54)

    def test_camada_webgl_preserva_diferenciacao_grafica(self):
        pontos = pd.DataFrame([
            {"Nº da O.S": "123", "Matrícula": "456", "Cidade": "Teresina",
             "Bairro": "Centro", "Latitude": -5.09, "Longitude": -42.80,
             "Status OS": "Aberta", "Serviço Executado": "Falta de água"},
            {"Nº da O.S": "124", "Matrícula": "457", "Cidade": "Teresina",
             "Bairro": "Centro", "Latitude": -5.091, "Longitude": -42.801,
             "Status OS": "Aberta", "Serviço Executado": "146005"},
        ])
        concentracoes = pd.DataFrame([{
            "ID_CONCENTRACAO": "THE C001", "LATITUDE": -5.09, "LONGITUDE": -42.8,
            "QTD_OS": 3, "QTD_MATRICULAS": 3, "BAIRROS": "CENTRO",
        }])
        poco = pd.DataFrame([{
            "IDENTIFICACAO_ATIVO": "THE-001", "NOME_POCO": "Poço 001",
            "MUNICIPIO": "Teresina", "LATITUDE": -5.09, "LONGITUDE": -42.8,
        }])
        logger = pd.DataFrame([{
            "IDENTIFICACAO_ATIVO": "FFDA78", "ENDERECO": "Centro",
            "MUNICIPIO": "Teresina", "LATITUDE": -5.092, "LONGITUDE": -42.802,
        }])
        bairro = [{
            "nome": "Centro", "municipio": "Teresina",
            "poligonos": [[[-5.09, -42.80], [-5.091, -42.80],
                           [-5.091, -42.801]]],
        }]
        evento = [{
            "bairro": bairro[0], "evento": {
                "Status": "Em andamento", "Serviço": "Reparo de rede",
                "Protocolo": "TST-1", "Código do Ativo": "THE-001",
            }, "cor": "#dc2626", "categoria": "Em andamento",
        }]
        mapa = criar_mapa(
            bairro, pontos, poco, logger, concentracoes, pd.DataFrame(),
            eventos_mapeados=evento, rotulos_equipamentos=True,
        )
        self.assertEqual(len(mapa.pontos), 5)
        self.assertEqual(len(mapa.raios), 1)
        self.assertEqual(len(mapa.feicoes), 2)
        camadas = mapa.camadas_disponiveis()
        for c in ("O.S.", "Concentrações", "Poço / Ativo", "Logger",
                  "Limites dos bairros", "Eventos de desabastecimento",
                  "Rótulos de ativos e loggers"):
            self.assertIn(c, camadas)
        os_pontos = [x for x in mapa.pontos if x["camada"] == "O.S."]
        self.assertEqual({tuple(x["cor"]) for x in os_pontos},
                         {(22, 119, 210, 215), (242, 140, 40, 215)})
        self.assertEqual({x["numero_os"] for x in os_pontos}, {"123", "124"})
        icones = [x for x in mapa.pontos if x.get("icone")]
        self.assertEqual(len(icones), 3)
        js = mapa.montar(ativas=set(mapa.camadas_disponiveis())).to_json()
        self.assertIn("IconLayer", js)
        self.assertIn("ScatterplotLayer", js)
        self.assertIn("GeoJsonLayer", js)
        self.assertIn("TextLayer", js)
        self.assertIn("THE C001", js)
        self.assertIn("TST-1", js)

    def test_reinicializa_so_grafico_e_preserva_estado_das_camadas(self):
        s = (ROOT / "farol_pydeck_compat.py").read_text("utf-8")
        self.assertIn("versao_foco=None", s)
        self.assertIn('chave_mapa}_foco_{int(versao_foco)', s)
        self.assertIn("key=chave_chart,", s)
        self.assertIn('chave_camadas = chave_mapa + "_camadas"', s)
        self.assertIn("chave_widget = f\"{chave_mapa}_camada_", s)

    def test_zoom_do_navegador_nao_atualiza_viewport_no_backend(self):
        s = (ROOT / "farol_pydeck_compat.py").read_text("utf-8")
        self.assertIn('on_select="rerun"', s)
        self.assertIn("selection_mode=\"single-object\"", s)
        self.assertIn('retorno["objeto_selecionado"] = ponto', s)
        self.assertIn('retorno["tipo_objeto"]', s)
        self.assertNotIn('retorno["center"]', s)
        self.assertNotIn('retorno["zoom"]', s)


if __name__ == "__main__":
    unittest.main()
