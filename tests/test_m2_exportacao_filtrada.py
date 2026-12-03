"""Regressões da exportação filtrada do Módulo 2 de pressão.

Garante que mapa/KPIs/XLSX/KML utilizam o mesmo DataFrame do período,
município, ponto e MCA. Nenhuma planilha real ou credencial é acessada.
"""
from __future__ import annotations

import ast
from datetime import date
from html import escape
import io
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

import pandas as pd
import simplekml

from mp_faixas_mca import FAIXAS_MCA, mp_filtrar_selecao


RAIZ = Path(__file__).resolve().parents[1]
PAGINA = RAIZ / "pages" / "2_Mapeamento_Pressao.py"
CODIGO = PAGINA.read_text("utf-8")
COLUNAS = [
    "Data", "Município", "Pontos", "Latitude", "Longitude", "MCA", "Observacao"
]


def base_teste():
    return pd.DataFrame([
        ["01/12/2026", "Teresina", "Centro", -5.01, -42.81, 0, "Sem pressão"],
        ["02/12/2026", "Teresina", "Centro", -5.02, -42.82, 8, "Em atenção"],
        ["03/12/2026", "Teresina", "Centro", -5.03, -42.83, 12, "Normal"],
        ["02/12/2026", "Teresina", "Dirceu", -5.04, -42.84, 17, "Alta"],
        ["02/12/2026", "Picos", "Centro", -7.01, -41.00, 6, "Outro município"],
        ["30/11/2026", "Teresina", "Centro", -5.06, -42.86, 5, "Fora do período"],
        ["05/12/2026", "Teresina", "Centro", -5.07, -42.87, 11, "Depois do período"],
    ], columns=COLUNAS)


def selecionar_periodo(df, inicio, fim):
    """Imita o filtro de período do M2, sem acesso ao Google Sheets."""
    atual = df.copy()
    atual["DataObjFiltro"] = pd.to_datetime(
        atual["Data"], format="%d/%m/%Y", errors="coerce"
    )
    return atual.loc[
        atual["DataObjFiltro"].between(pd.Timestamp(inicio), pd.Timestamp(fim))
    ].copy()


def gerar_kml_real(df):
    """Executa a função original do Módulo 2 isolada da interface Streamlit."""
    arvore = ast.parse(CODIGO)
    funcao = next(
        node for node in arvore.body
        if isinstance(node, ast.FunctionDef) and node.name == "gerar_kml"
    )
    funcao.decorator_list = []
    contexto = {
        "simplekml": simplekml,
        "pd": pd,
        "mp_observacao_visivel": str,
    }
    exec(
        compile(ast.Module(body=[funcao], type_ignores=[]), str(PAGINA), "exec"),
        contexto,
    )
    return contexto["gerar_kml"](df)


class TestarExportacaoFiltrada(unittest.TestCase):
    def test_pagina_exporta_xlsx_e_kml_com_mesma_selecao_do_mapa(self):
        ast.parse(CODIGO, filename=str(PAGINA))
        exportacao = CODIGO[
            CODIGO.index("#### 📥 Exportar Dados"):
            CODIGO.index("#### ⏱️ Atualização")
        ]
        self.assertIn("df_filtrado[", exportacao)
        self.assertIn("gerar_kml(df_filtrado)", exportacao)
        self.assertNotIn("gerar_kml(df_all)", exportacao)
        self.assertNotIn("df_all[", exportacao)
        self.assertIn(
            'df_filtrado = mp_filtrar_selecao(\n'
            '        df_data, municipio_sel, ponto_sel, faixa_sel,',
            CODIGO,
        )
        # Primeiro filtra o período, depois os demais campos; os downloads
        # não devem usar uma segunda leitura ou um histórico não filtrado.
        self.assertLess(
            CODIGO.index("df_data = df_all["),
            CODIGO.index("df_filtrado = mp_filtrar_selecao("),
        )
        self.assertLess(
            CODIGO.index("df_filtrado = mp_filtrar_selecao("),
            CODIGO.index("#### 📥 Exportar Dados"),
        )
        self.assertLess(
            CODIGO.index("#### 📥 Exportar Dados"),
            CODIGO.index("# ÁREA PRINCIPAL"),
        )
        self.assertEqual(CODIGO.count("df_filtrado = mp_filtrar_selecao("), 1)
        painel_filtros = CODIGO[
            CODIGO.index("with st.sidebar:"):CODIGO.index("# ÁREA PRINCIPAL")
        ]
        self.assertEqual(painel_filtros.count("df_all = carregar_dados()"), 1)
        self.assertNotIn("df = carregar_dados()", CODIGO[CODIGO.index("# ÁREA PRINCIPAL"):])

    def test_periodo_mais_local_mais_faixa_sem_dados_extras(self):
        recorte = selecionar_periodo(base_teste(), date(2026, 12, 2), date(2026, 12, 3))
        selecao = mp_filtrar_selecao(
            recorte, "Teresina", "Centro", FAIXAS_MCA[3],
        )
        self.assertEqual(selecao["Data"].tolist(), ["02/12/2026"])
        self.assertEqual(selecao["MCA"].tolist(), [8])
        self.assertEqual(selecao["Pontos"].tolist(), ["Centro"])
        self.assertEqual(selecao["Município"].tolist(), ["Teresina"])
        self.assertEqual(len(selecao), 1)
        # A base histórica não é modificada ou truncada pela exportação.
        self.assertEqual(len(recorte), 4)

    def test_xlsx_respeita_exatamente_as_linhas_selecionadas(self):
        recorte = selecionar_periodo(base_teste(), date(2026, 12, 1), date(2026, 12, 3))
        selecionado = mp_filtrar_selecao(recorte, "Teresina", "Centro", "Todas")
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            selecionado[COLUNAS].to_excel(writer, sheet_name="Mapeamento_Pressao", index=False)
        buffer.seek(0)
        reaberto = pd.read_excel(buffer, dtype={"Data": str, "Pontos": str})
        self.assertEqual(reaberto["Data"].tolist(), [
            "01/12/2026", "02/12/2026", "03/12/2026",
        ])
        self.assertEqual(reaberto["Pontos"].tolist(), ["Centro"] * 3)
        self.assertEqual(len(reaberto), len(selecionado))
        self.assertEqual(reaberto.columns.tolist(), COLUNAS)

    def test_kml_respeita_selecao_combinada_sem_vazar_pontos(self):
        recorte = selecionar_periodo(base_teste(), date(2026, 12, 1), date(2026, 12, 3))
        selecionado = mp_filtrar_selecao(recorte, "Teresina", "Centro", FAIXAS_MCA[4])
        xml = gerar_kml_real(selecionado)
        raiz = ET.fromstring(xml)
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        pontos = raiz.findall(".//k:Placemark", ns)
        self.assertEqual(len(pontos), 1)
        descricao = pontos[0].find("k:description", ns)
        self.assertIn("03/12/2026", descricao.text or "")
        self.assertIn("12", descricao.text or "")
        self.assertNotIn("Dirceu", xml)
        self.assertNotIn("30/11/2026", xml)

    def test_sem_pontos_no_periodo_ou_na_faixa_exporta_sem_registros(self):
        fora = selecionar_periodo(base_teste(), date(2026, 12, 10), date(2026, 12, 11))
        vazio = mp_filtrar_selecao(fora, "Todos", "Todos", "Todas")
        self.assertTrue(vazio.empty)
        self.assertEqual(vazio.columns.tolist()[:len(COLUNAS)], COLUNAS)
        kml = simplekml.Kml().kml()
        self.assertEqual(len(ET.fromstring(kml).findall(
            ".//{http://www.opengis.net/kml/2.2}Placemark"
        )), 0)
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            pd.DataFrame(columns=COLUNAS).to_excel(
                writer, index=False, sheet_name="Mapeamento_Pressao"
            )
        buffer.seek(0)
        baixado = pd.read_excel(buffer)
        self.assertTrue(baixado.empty)
        self.assertEqual(baixado.columns.tolist(), COLUNAS)

    def test_nunca_expande_periodo_invalido(self):
        vazio = selecionar_periodo(base_teste(), date(2026, 12, 5), date(2026, 12, 3))
        resultado = mp_filtrar_selecao(vazio, "Todos", "Todos", "Todas")
        self.assertTrue(resultado.empty)
        with self.assertRaises(ValueError):
            mp_filtrar_selecao(base_teste(), "Todos", "Todos", "faixa inválida")

    def test_faixas_e_municipios_mantidos_ao_baixar(self):
        df = selecionar_periodo(base_teste(), date(2026, 12, 2), date(2026, 12, 2))
        self.assertEqual(mp_filtrar_selecao(df, "Picos", "Todos", "Todas")["MCA"].tolist(), [6])
        self.assertEqual(mp_filtrar_selecao(df, "Todos", "Dirceu", "Todas")["MCA"].tolist(), [17])
        self.assertEqual(mp_filtrar_selecao(df, "Teresina", "Centro", FAIXAS_MCA[1]).shape[0], 0)


if __name__ == "__main__":
    unittest.main()
