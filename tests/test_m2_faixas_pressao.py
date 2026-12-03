"""Regressão das cinco faixas do Módulo 2 — Mapeamento de Pressão.

Não acessa planilhas; as leituras usadas nos testes são apenas exemplos.
"""
import ast
from pathlib import Path
import re
import unittest

import pandas as pd

from mp_faixas_mca import (
    FAIXAS_MCA, mp_classificar_pressao, mp_prioridade_pressao,
    mp_mascaras_pressao, mp_filtrar_faixa, mp_contar_faixas,
    COR_SEM_PRESSAO, COR_BAIXA_PRESSAO, COR_EM_ATENCAO,
    COR_NORMAL, COR_ALTA_PRESSAO,
)


ROOT = Path(__file__).resolve().parents[1]
M2 = ROOT / "pages" / "2_Mapeamento_Pressao.py"
M1 = ROOT / "pages" / "1_Baixa_Pressao.py"


class TesteFaixasMCA(unittest.TestCase):
    def test_limites_sem_lacunas_entre_9_e_10(self):
        casos = [
            (0, "Sem Pressão", COR_SEM_PRESSAO, 5),
            (0.01, "Baixa Pressão", COR_BAIXA_PRESSAO, 4),
            (5, "Baixa Pressão", COR_BAIXA_PRESSAO, 4),
            (5.01, "Em Atenção", COR_EM_ATENCAO, 3),
            (9, "Em Atenção", COR_EM_ATENCAO, 3),
            (9.99, "Em Atenção", COR_EM_ATENCAO, 3),
            (10, "Normal", COR_NORMAL, 2),
            (10.5, "Normal", COR_NORMAL, 2),
            (15, "Normal", COR_NORMAL, 2),
            (15.01, "Alta Pressão", COR_ALTA_PRESSAO, 1),
        ]
        for valor, classe, cor, prioridade in casos:
            with self.subTest(valor=valor):
                self.assertEqual(mp_classificar_pressao(valor), (classe, cor))
                self.assertEqual(mp_prioridade_pressao(valor), prioridade)

    def test_faixas_exclusivas_e_kpis_somam_total(self):
        base = pd.DataFrame({"MCA": [0, 2.5, 5, 5.001, 9, 9.9, 10, 15, 15.0001, 20]})
        mascaras = mp_mascaras_pressao(base["MCA"])
        self.assertEqual(len(mascaras), 5)
        self.assertEqual([int(x.sum()) for x in mascaras.values()], [1, 2, 3, 2, 2])
        self.assertTrue((pd.DataFrame(mascaras).sum(axis=1) == 1).all())
        contagens = mp_contar_faixas(base)
        self.assertEqual(list(contagens.values()), [1, 2, 3, 2, 2])
        self.assertEqual(sum(contagens.values()), len(base))

    def test_filtro_por_faixa_restringe_apenas_mca_sem_afetar_outras_colunas(self):
        base = pd.DataFrame({
            "MCA": [0, 3, 9.2, 10, 12, 16],
            "Pontos": ["Bairro A"] * 6,
            "Data": ["03/12/2026"] * 6,
        })
        self.assertIs(mp_filtrar_faixa(base, "Todas"), base)
        esperados = [[0], [3], [9.2], [10, 12], [16]]
        for faixa, valores in zip(FAIXAS_MCA[1:], esperados):
            with self.subTest(faixa=faixa):
                filtrado = mp_filtrar_faixa(base, faixa)
                self.assertEqual(filtrado["MCA"].tolist(), valores)
                self.assertTrue(filtrado["Pontos"].eq("Bairro A").all())
                self.assertTrue(filtrado["Data"].eq("03/12/2026").all())

    def test_mca_invalidas_ou_ausentes_nao_sao_classificadas(self):
        base = pd.DataFrame({"MCA": [float("nan"), float("inf"), "-3", "erro", 10]})
        contagens = mp_contar_faixas(base)
        self.assertEqual(sum(contagens.values()), 1)
        self.assertEqual(contagens[FAIXAS_MCA[4]], 1)
        self.assertEqual(sum(mp_contar_faixas(base.iloc[0:0]).values()), 0)
        for valor in [-3, float("nan"), float("inf")]:
            with self.subTest(valor=valor):
                with self.assertRaises(ValueError):
                    mp_classificar_pressao(valor)

    def test_paleta_identica_modulo_1(self):
        codigo_m1 = M1.read_text(encoding="utf-8")
        cores = {
            "COR_SEM_PRESSAO": COR_SEM_PRESSAO,
            "COR_BAIXA_PRESSAO": COR_BAIXA_PRESSAO,
            "COR_EM_ATENCAO": COR_EM_ATENCAO,
            "COR_NORMAL": COR_NORMAL,
            "COR_ALTA_PRESSAO": COR_ALTA_PRESSAO,
        }
        for nome, cor in cores.items():
            padrao = rf"^{nome}\s*=\s*\"(#[0-9A-Fa-f]{{6}})\""
            achado = re.search(padrao, codigo_m1, flags=re.MULTILINE)
            self.assertIsNotNone(achado, nome)
            self.assertEqual(cor.lower(), achado.group(1).lower())

    def test_pagina_usa_mesma_regra_para_filtro_kpis_mapa_e_legenda(self):
        codigo = M2.read_text(encoding="utf-8")
        ast.parse(codigo)
        self.assertIn("from mp_faixas_mca import (", codigo)
        self.assertIn('"Faixa de MCA",\n        FAIXAS_MCA,', codigo)
        self.assertIn("df_filtrado = mp_filtrar_selecao(", codigo)
        self.assertIn("contagens_mca = mp_contar_faixas(df_filtrado)", codigo)
        self.assertIn("prioridade = mp_prioridade_pressao(mca)", codigo)
        self.assertIn("classificacao, cor = mp_classificar_pressao(mca)", codigo)
        self.assertIn("Normal (10 a 15 MCA)", codigo)
        self.assertIn("Alta Pressão (> 15 MCA)", codigo)
        self.assertIn('style="color:{COR_NORMAL}"', codigo)
        self.assertNotIn("Normais (> 5 MCA)", codigo)
        self.assertNotIn("Em Atenção (&gt; 5 a 15)", codigo)
        self.assertIn("k1, k2, k3 = st.columns(3)", codigo)
        self.assertIn("k4, k5, k6 = st.columns(3)", codigo)
        self.assertIn("FAIXAS_MCA[3]", codigo)
        self.assertIn("FAIXAS_MCA[4]", codigo)
        self.assertLess(
            codigo.index("df_filtrado = mp_filtrar_selecao("),
            codigo.index("#### 📥 Exportar Dados"),
        )
        self.assertLess(
            codigo.index("df_filtrado = mp_filtrar_selecao("),
            codigo.index("# ÁREA PRINCIPAL"),
        )
        self.assertIn("gerar_kml(df_filtrado)", codigo)


if __name__ == "__main__":
    unittest.main()
