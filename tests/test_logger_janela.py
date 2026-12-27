import ast
import sys
import unittest
from datetime import date, time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
from logger_janela import limites, selecionar_janela


def carregar(arquivo, *funcoes):
    caminho = Path(__file__).resolve().parents[1] / arquivo
    contexto = {"pd":pd}
    for no in ast.parse(caminho.read_text(encoding="utf8")).body:
        if isinstance(no,ast.FunctionDef) and no.name in funcoes:
            exec(compile(ast.Module([no], type_ignores=[]),str(caminho),"exec"),contexto)
    return contexto


resumo = carregar("pages/4_4_Analise_de_Logger.py","_resumo_faixa","fnumero")["_resumo_faixa"]
avaliar = carregar("m8_comportamento_logger.py","_avaliar")["_avaliar"]
DIA = date(2026,12,27)


class Janela(unittest.TestCase):
    def test_mesma_faixa_historica(self):
        for hora, minutos in [(time(9,7),15),(time(9,30),30),(time(9,30),95),(time(23,40),85)]:
            with self.subTest(hora=hora,minutos=minutos):
                fim = (pd.Timestamp.combine(DIA,hora)+pd.Timedelta(minutes=minutos)).time()
                a,b = limites(DIA,hora,fim,"America/Fortaleza")
                linhas = []
                for d in range(6):
                    for minuto in [-1,0,3,6,9,minutos-1,minutos]:
                        t = a - pd.Timedelta(days=d) + pd.Timedelta(minutes=minuto)
                        valor = 99 if minuto in (-1,minutos) else (10 if d else 7)
                        linhas.append((t,valor))
                dados = pd.DataFrame(sorted(linhas),columns=["data","pressao"])
                r = resumo(dados,a,b,None)
                self.assertEqual((len(r[0]),r[1],r[2],r[3],r[4],r[7],r[8]),(5,7,7,10,-3,5,25))
                v = avaliar(dados,a,b)
                self.assertEqual((len(v["atual"]),v["media"],v["mediana"],v["n_med"]),(5,7,10,25))

    def test_vistoria(self):
        a,b = limites(DIA,time(23,10),time(0,5),vistoria=True)
        self.assertEqual((a.day,b.day),(26,27))
        ns = pd.Timedelta(nanoseconds=1)
        dados = pd.DataFrame({"data":[a,a+pd.Timedelta(minutes=15),b,b+pd.Timedelta(seconds=1)],
                              "pressao":[1,5,7,80]})
        r = avaliar(dados,a+ns,b+ns)
        self.assertEqual(r["atual"].pressao.tolist(),[5,7])

    def test_iguais(self):
        with self.assertRaises(ValueError):
            limites(DIA,time(9),time(9))

    def test_padrao(self):
        st = MagicMock()
        col = [MagicMock() for _ in range(3)]
        st.columns.return_value = col
        for c in col:
            c.time_input.side_effect = c.date_input.side_effect = lambda label,**kw:kw["value"]
        ultimo = pd.Timestamp("2026-12-27 00:04:30")
        with patch.dict(sys.modules,{"streamlit":st}):
            a,b,_ = selecionar_janela(ultimo,"exemplo")
        self.assertEqual(b-a,pd.Timedelta(minutes=30))
        self.assertTrue(a<=ultimo<b)

    def test_lacunas_nao_indicam_persistencia(self):
        a,b = limites(DIA,time(8),time(12))
        dados = pd.DataFrame({"data":pd.date_range(a,periods=4,freq="45min"),"pressao":[0,0,0,9]})
        self.assertNotEqual(resumo(dados,a,b,None)[5],"Alta prioridade")

    def test_sem_leituras(self):
        a,b = limites(DIA,time(8),time(12))
        dados = pd.DataFrame({"data":[b],"pressao":[10]})
        for fn in (resumo,avaliar):
            with self.assertRaises(ValueError):
                fn(dados,a,b,None)
