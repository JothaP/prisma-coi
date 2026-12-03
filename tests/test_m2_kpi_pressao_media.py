"""Regressões do KPI Pressão média no Módulo 2."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

import pandas as pd

from mp_kpi_pressao import media_pressao_mca


ROOT = Path(__file__).resolve().parents[1]
PAGINA = ROOT / "pages" / "2_Mapeamento_Pressao.py"


class TesteMediaPressaoModulo2(unittest.TestCase):
    def test_media_da_area_e_periodo_filtrados(self):
        dados = pd.DataFrame([
            {"Data": "01/12/2026", "Município": "Teresina", "Pontos": "CENTRO", "MCA": 0},
            {"Data": "02/12/2026", "Município": "Teresina", "Pontos": "CENTRO", "MCA": 8},
            {"Data": "02/12/2026", "Município": "Teresina", "Pontos": "CENTRO", "MCA": 10},
            {"Data": "02/12/2026", "Município": "Teresina", "Pontos": "OUTRO BAIRRO", "MCA": 25},
            {"Data": "01/11/2026", "Município": "Teresina", "Pontos": "CENTRO", "MCA": 35},
            {"Data": "01/12/2026", "Município": "Outra cidade", "Pontos": "CENTRO", "MCA": 45},
        ])
        df = dados.loc[
            dados["Data"].isin(["01/12/2026", "02/12/2026"])
            & dados["Município"].eq("Teresina")
            & dados["Pontos"].eq("CENTRO")
        ]
        self.assertAlmostEqual(media_pressao_mca(df), 6.0)
        # A medição de zero integra a média, mas não é um valor ausente.
        self.assertEqual(len(df), 3)

    def test_respeita_tambem_o_filtro_da_faixa(self):
        med = pd.DataFrame({"MCA": [0, 1, 5, 11]})
        filtradas = med.loc[(med["MCA"] > 0) & (med["MCA"] <= 5)]
        self.assertEqual(media_pressao_mca(filtradas), 3.0)

    def test_ignora_invalidos_sem_substituir_por_zero(self):
        med = pd.DataFrame({"MCA": ["12,50", "7.5", "", None, "NaN", "inf", "-3"]})
        self.assertAlmostEqual(media_pressao_mca(med), 10.0)

    def test_sem_medicoes_validas_retorna_ausencia(self):
        self.assertIsNone(media_pressao_mca(pd.DataFrame(columns=["MCA"])))
        self.assertIsNone(media_pressao_mca(pd.DataFrame({"MCA": [None, "nan", "-2"]})))
        self.assertIsNone(media_pressao_mca(pd.DataFrame({"Pontos": ["Centro"]})))

    def test_kpi_utiliza_dataframe_do_mapa_apos_filtros(self):
        codigo = PAGINA.read_text("utf-8")
        ast.parse(codigo)
        self.assertIn("from mp_kpi_pressao import media_pressao_mca", codigo)
        self.assertIn("media_mca = media_pressao_mca(df_filtrado)", codigo)
        self.assertIn("k1, k2, k3, k4, k5 = st.columns(5)", codigo)
        self.assertIn('"Pressão média (mca)"', codigo)
        self.assertIn('f"{media_mca:.2f}".replace(".", ",")', codigo)
        # O cálculo não pode utilizar df_all ou df_data antes dos filtros.
        filtro_ponto = codigo.index('if ponto_sel != "Todos":', codigo.index("# ÁREA PRINCIPAL"))
        filtro_faixa = codigo.index('if faixa_sel == "Críticos (0 MCA)":', filtro_ponto)
        metrica = codigo.index("media_mca = media_pressao_mca(df_filtrado)", filtro_faixa)
        self.assertLess(filtro_ponto, filtro_faixa)
        self.assertLess(filtro_faixa, metrica)


if __name__ == "__main__":
    unittest.main()
