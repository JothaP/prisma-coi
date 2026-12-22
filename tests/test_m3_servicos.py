"""Testa a seleção e o agrupamento do Farol sem iniciar a página Streamlit."""
import ast
import math
from pathlib import Path
import unittest

import pandas as pd


def carregar_funcoes():
    arquivo = Path(__file__).resolve().parents[1] / "pages" / "3_Farol_Operacional.py"
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    contexto = dict(pd=pd, math=math, limpar_nome_bairro=str,
                    unidade_da_cidade_farol=lambda cidade, bairro: cidade)
    constantes = {"RAIO_CONCENTRACAO_PADRAO", "MINIMO_OS_CONCENTRACAO_PADRAO",
                  "CABECALHO_CONCENTRACOES"}
    for no in arvore.body:
        if isinstance(no, ast.Assign) and getattr(no.targets[0], "id", "") in constantes:
            contexto[no.targets[0].id] = ast.literal_eval(no.value)
        if isinstance(no, ast.FunctionDef) and no.name in {
            "filtrar_servicos_farol", "criar_concentracoes", "parse_float", "distancia_metros"
        }:
            no.decorator_list = []
            exec(compile(ast.Module([no], type_ignores=[]), str(arquivo), "exec"), contexto)
    return contexto


funcoes = carregar_funcoes()
filtrar = funcoes["filtrar_servicos_farol"]
agrupar = funcoes["criar_concentracoes"]


def base(servicos, unidade="THE"):
    return pd.DataFrame({"Serviço Executado": servicos, "Cidade": unidade, "Bairro": "Centro",
                         "Latitude": -5.1, "Longitude": -42.8, "Matrícula": "123"})


class ServicosFarol(unittest.TestCase):
    def test_mapa_preserva_base(self):
        df = base([146003, "146008 - descrição", "146003 / descrição", 146008.0,
                   None, "", "146005", "146005 - ref. 146003", "1460039", "1146008", "146003.5"])
        original = df.copy()
        self.assertEqual(list(filtrar(df).index), [0, 1, 2, 3])
        pd.testing.assert_frame_equal(df, original)
        self.assertTrue(filtrar(df.drop(columns="Serviço Executado")).empty)

    def test_minimo_e_unidades(self):
        for unidade in ("THE", "TIM", "API"):
            df = base(["146003", "146008", "146005", "outro"], unidade)
            self.assertTrue(agrupar(df)[0].empty)
            df.loc[3, "Serviço Executado"] = "146003"
            grupos, pontos = agrupar(df)
            self.assertEqual(grupos["QTD_OS"].tolist(), [3])
            self.assertEqual(grupos.iloc[0]["ID_CONCENTRACAO"], unidade + " C001")
            self.assertNotIn("146005", pontos["Serviço Executado"].tolist())

    def test_excluida_nao_conecta_pontos(self):
        df = base(["146003", "146005", "146008", "146003"])
        df["Latitude"] = [-5.100, -5.106, -5.112, -5.113]
        self.assertTrue(agrupar(df)[0].empty)
        self.assertTrue(agrupar(base(["146005"] * 3))[0].empty)
