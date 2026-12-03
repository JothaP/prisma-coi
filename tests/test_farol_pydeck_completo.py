"""Laboratório: cópia real de todas as funções consultivas do Farol M3.

Os testes não executam páginas Streamlit, não conectam ao Supabase e não
escrevem em fontes de produção.
"""
import ast
from pathlib import Path
import unittest

import folium

from farol_pydeck_compat import (
    converter_mapa, _elementos_mapa, _objetos, ESTILO_MAPA,
)

ROOT = Path(__file__).resolve().parents[1]
M3 = ROOT / "pages" / "3_Farol_Operacional.py"
COPIA = ROOT / "laboratorio" / "farol_pydeck_m3_completo.py"
AMBIENTE = ROOT / "pages" / "Ambiente_de_Teste.py"


class TesteEspelhoIntegralFarol(unittest.TestCase):
    def test_todas_as_funcoes_do_m3_foram_copiadas(self):
        original = ast.parse(M3.read_text("utf-8"))
        teste = ast.parse(COPIA.read_text("utf-8"))
        funcoes = lambda arv: {
            node.name for node in arv.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        ausentes = funcoes(original) - funcoes(teste)
        self.assertFalse(ausentes, f"Funções do M3 ausentes no laboratório: {ausentes}")
        self.assertGreater(len(funcoes(teste)), 85)
        self.assertIn("criar_mapa", funcoes(teste))
        self.assertIn("criar_mapa_panorama_v2", funcoes(teste))
        self.assertIn("criar_concentracoes", funcoes(teste))
        self.assertIn("gerar_pdf_concentracao", funcoes(teste))
        self.assertIn("atualizar_evento_cadastrado", funcoes(teste))

    def test_isolamento_sem_gravacoes_em_producao(self):
        codigo = COPIA.read_text("utf-8")
        pagina = AMBIENTE.read_text("utf-8")
        self.assertIn('exigir_acesso_modulo("teste")', pagina)
        self.assertIn('exigir_acesso_modulo("3")', pagina)
        self.assertIn("PODE_EDITAR_FAROL = False", codigo)
        self.assertIn("return _cliente_sheets_readonly()", codigo)
        self.assertIn("from farol_pydeck_aux import (", codigo)
        self.assertIn("from farol_pydeck_compat import st_folium", codigo)
        self.assertNotIn("from streamlit_folium import st_folium", codigo)
        self.assertIn("st.warning(", codigo)
        self.assertNotIn("st.set_page_config(", codigo)
        self.assertNotIn("st.session_state.pop(\"acomp_farol_contexto\", None)", codigo)
        self.assertIn("st.session_state[\"farol_pydeck_lab_", codigo)
        self.assertIn("SPREADSHEET_ID = str(st.secrets.get(\"farol_producao_spreadsheet_id\"", codigo)

    def test_limpeza_da_producao_bloqueada_no_laboratorio(self):
        codigo = COPIA.read_text("utf-8")
        arvore = ast.parse(codigo)
        funcoes = {
            item.name: item for item in arvore.body
            if isinstance(item, ast.FunctionDef)
        }
        rotina = funcoes["limpar_dados_operacionais_admin"]
        self.assertIsInstance(rotina.body[1], ast.Expr)
        self.assertIsInstance(rotina.body[1].value, ast.Call)
        self.assertEqual(rotina.body[1].value.func.id, "exigir_edicao_farol")
        self.assertIn('if PERFIL_FAROL == "admin" and PODE_EDITAR_FAROL:', codigo)
        self.assertIn(
            'st.error("A limpeza de dados da produção não está disponível no Ambiente de Teste.")',
            codigo,
        )

    def test_importacao_local_para_simulacao_sem_escrita(self):
        codigo = COPIA.read_text("utf-8")
        self.assertIn('"📥 Simular importação de O.S."', codigo)
        self.assertIn('consolidar_arquivos_importacao(arquivos_simulacao, "PONTOS")', codigo)
        self.assertIn('st.session_state["farol_pydeck_lab_pontos_simulados"] = pontos_teste', codigo)
        self.assertIn('df_pontos = base_simulada.copy()', codigo)
        self.assertIn('st.session_state.pop("farol_pydeck_lab_pontos_simulados", None)', codigo)
        self.assertIn('A simulação usa uma base em memória e NÃO altera a aba PONTOS', codigo)

    def test_simulacao_de_coordenadas_em_memoria(self):
        codigo = COPIA.read_text("utf-8")
        arvore = ast.parse(codigo)
        funcoes = {
            no.name: no for no in arvore.body
            if isinstance(no, ast.FunctionDef)
        }
        simulacao = funcoes["modal_simular_correcao_coordenadas_os"]
        corpo_simulacao = ast.get_source_segment(codigo, simulacao)
        self.assertIn('st.session_state["farol_pydeck_lab_correcoes_simuladas"]', corpo_simulacao)
        self.assertNotIn("registrar_correcao(", corpo_simulacao)
        self.assertNotIn("obter_planilha(", corpo_simulacao)
        self.assertNotIn("substituir_aba(", corpo_simulacao)
        self.assertIn("numero_coordenada(", corpo_simulacao)
        self.assertIn("distancia > 5000", corpo_simulacao)
        self.assertIn("Desfazer correção simulada", corpo_simulacao)

    def test_simulacao_integrada_ao_mapa_sem_autorizar_edicao_m3(self):
        codigo = COPIA.read_text("utf-8")
        self.assertIn("PODE_EDITAR_FAROL = False", codigo)
        self.assertIn("st.session_state.get(\"farol_pydeck_lab_correcoes_simuladas\", {})", codigo)
        self.assertIn("df_pontos = aplicar_correcoes(", codigo)
        self.assertIn("modal_simular_correcao_coordenadas_os(", codigo)
        self.assertIn("🧪 Testar correção de coordenadas da O.S.", codigo)
        self.assertIn("🧪 Simular correção desta O.S.", codigo)
        self.assertIn("Desfazer todas as correções simuladas", codigo)

    def test_conversao_todos_os_tipos_cartograficos(self):
        mapa = folium.Map(location=[-5.09, -42.80], zoom_start=12)
        grupo = folium.FeatureGroup(name="O.S. individuais")
        folium.CircleMarker(
            [-5.09, -42.80], radius=5, color="blue", fill=True,
            tooltip="O.S. 90001 — selecionar",
        ).add_to(grupo)
        folium.Marker(
            [-5.08, -42.79], tooltip="Concentração THE C001",
        ).add_to(grupo)
        grupo.add_to(mapa)
        folium.Circle(
            [-5.08, -42.79], radius=750, color="purple",
        ).add_to(mapa)
        folium.Polygon(
            [[-5.09, -42.80], [-5.10, -42.80], [-5.09, -42.79]],
            color="red", tooltip="Evento",
        ).add_to(mapa)
        folium.GeoJson({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"bairro": "Centro"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[-42.8, -5.09], [-42.81, -5.09],
                                     [-42.81, -5.1], [-42.8, -5.09]]],
                },
            }],
        }).add_to(mapa)
        mapa.fit_bounds([[-5.1, -42.81], [-5.08, -42.79]])
        pontos, circulos, feicoes, limites, ajuste = _elementos_mapa(mapa)
        self.assertEqual(len(pontos), 2)
        self.assertEqual(len(circulos), 1)
        self.assertEqual(len(feicoes), 2)
        self.assertEqual(len(limites), 3)
        self.assertIsNotNone(ajuste)
        self.assertTrue(any(p["titulo"].startswith("O.S. 90001") for p in pontos))
        deck = converter_mapa(mapa)
        json = deck.to_json()
        self.assertIn("farol_pdeck_pontos", json)
        self.assertIn("farol_pdeck_raios", json)
        self.assertIn("farol_pdeck_poligonos", json)
        self.assertIn("ScatterplotLayer", json)
        self.assertIn("GeoJsonLayer", json)
        self.assertIn("positron-gl-style", ESTILO_MAPA)

    def test_selecao_de_marcador_tem_coordenadas_reais(self):
        estado = {"selection": {"objects": {
            "farol_pdeck_pontos": [
                {"latitude": -5.13, "longitude": -42.78, "titulo": "O.S. 123"},
            ]
        }}}
        self.assertEqual(
            _objetos(estado)["farol_pdeck_pontos"][0]["latitude"], -5.13
        )
        fonte = (ROOT / "farol_pydeck_compat.py").read_text("utf-8")
        self.assertIn('on_select="rerun"', fonte)
        self.assertIn('"last_object_clicked"', fonte)
        self.assertIn('"last_object_clicked_tooltip"', fonte)

    def test_leitura_graficos_nao_limpa_aba(self):
        fonte = (ROOT / "farol_pydeck_aux.py").read_text("utf-8")
        self.assertIn("def indice_do_dia(", fonte)
        self.assertIn("_cliente_sheets_readonly", fonte)
        self.assertNotIn("aba.clear(", fonte)
        self.assertNotIn("aba.update(", fonte)
        self.assertNotIn("aba.delete_rows(", fonte)


if __name__ == "__main__":
    unittest.main()
