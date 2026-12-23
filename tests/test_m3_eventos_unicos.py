"""Valida a montagem do detalhe e do PDF sem executar a interface do Farol."""
import ast
from datetime import date, datetime
import math
from pathlib import Path
import re
from types import SimpleNamespace
import unicodedata
import unittest
from zoneinfo import ZoneInfo
import pandas as pd


def carregar():
    arquivo = Path(__file__).resolve().parents[1] / "pages/3_Farol_Operacional.py"
    ambiente = dict(globals(), FUSO_FAROL=ZoneInfo("America/Fortaleza"),
                    st=SimpleNamespace(session_state={"farol_v2_data_consulta": date(2026,12,22)}))
    nomes = {"dados_relatorio_concentracao", "evento_pertinente_data_analise",
             "normalizar_texto", "normalizar_municipio", "limpar_nome_bairro",
             "identificar_correspondencia_territorial_evento_os", "indexar_geometrias_evento",
             "interpretar_data_operacional", "classificar_os_por_evento", "classificar_status_evento",
             "normalizar_coordenada", "parse_float", "descricao_eventos_pdf",
             "endereco_contem_localidade", "normalizar_localidade_busca"}
    for no in ast.parse(arquivo.read_text(encoding="utf-8")).body:
        if isinstance(no, ast.FunctionDef) and no.name in nomes:
            no.decorator_list = []
            exec(compile(ast.Module([no], type_ignores=[]), str(arquivo), "exec"), ambiente)
    ambiente["evento_abrange_municipio"] = lambda texto: False
    ambiente["extrair_bairros_evento"] = lambda texto, *_: [{"bairro": texto}]
    return ambiente


FUNCOES = carregar()
EVENTO = {"Protocolo":"67292979", "Cidade":"Timon", "Status":"✅ Concluído",
          "Áreas Impactadas":"CAJUEIRO", "Serviço":"Falta de Energia Elétrica",
          "Descrição do Serviço":"Falta de Energia na ETA",
          "Início":"22/12/2026 07:00h", "Término Real":"22/12/2026 22:14h"}


class EventosUnicos(unittest.TestCase):
    def montar(self, *linhas):
        base = pd.DataFrame(linhas)
        antes = base.copy()
        pontos = pd.DataFrame({"_grupo":[1,1,1], "Cidade":"Timon",
                               "Bairro":["CAJUEIRO","CENTRO","CAJUEIRO"],
                               "Dt. Emissão":["22/12/2026 12:00h","22/12/2026 11:00h","22/12/2026 01:00h"]},
                              index=[8,11,14])
        ordens, _, eventos = FUNCOES["dados_relatorio_concentracao"](
            {"GRUPO":1,"ID_CONCENTRACAO":"TIM C001"}, pontos, pd.DataFrame(), base)
        pd.testing.assert_frame_equal(base, antes)
        return ordens, eventos

    def test_timon(self):
        ordens, eventos = self.montar(EVENTO, EVENTO, dict(EVENTO, Protocolo="67292979.0 "))
        self.assertEqual(eventos["Protocolo"].tolist(), ["67292979"])
        self.assertEqual(eventos.iloc[0]["Bairros coincidentes"], "CAJUEIRO")
        vinculadas, _ = FUNCOES["classificar_os_por_evento"](ordens, eventos)
        self.assertEqual(list(vinculadas.index), [8])

    def test_preserva_vinculos(self):
        ordens, eventos = self.montar(EVENTO, {**EVENTO,"Áreas Impactadas":"CENTRO"})
        self.assertEqual(eventos["Bairros coincidentes"].tolist(), ["CAJUEIRO, CENTRO"])
        vinculadas, _ = FUNCOES["classificar_os_por_evento"](ordens, eventos)
        self.assertEqual(list(vinculadas.index), [8,11])

    def test_eventos_distintos(self):
        _, eventos = self.montar(EVENTO, dict(EVENTO, Protocolo="67292980"),
                                 {**EVENTO,"Início":"22/12/2026 08:00h"},
                                 {**EVENTO,"Protocolo":"","Código do Ativo":"A"},
                                 {**EVENTO,"Protocolo":"","Código do Ativo":"B"})
        self.assertEqual(len(eventos), 5)
