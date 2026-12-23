import ast
import importlib
from datetime import date, datetime
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

import lab23_dados as dados

DIA = date(2026, 12, 23)
ROOT = Path(__file__).resolve().parents[1]


class Indicadores(unittest.TestCase):
    def test_paridade_com_farol(self):
        def funcoes(arquivo):
            arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
            saida = {}
            for no in arvore.body:
                if isinstance(no, ast.FunctionDef):
                    no.decorator_list = []
                    saida[no.name] = ast.dump(no)
                if isinstance(no, ast.Assign) and isinstance(no.targets[0], ast.Name):
                    saida[no.targets[0].id] = ast.dump(no.value)
            return saida
        lab = funcoes(ROOT / "lab23_farol.py")
        oficial = funcoes(ROOT / "pages/3_Farol_Operacional.py")
        self.assertIn("criar_concentracoes", lab)
        for nome, valor in lab.items():
            self.assertEqual(valor, oficial[nome], nome)

    def test_pressao(self):
        df = pd.DataFrame({
            "Municipio": ["A","A","A","B","B","B","B","B"],
            "Bairro": ["Vila A","VILA A","Centro","Centro","Vila A","Centro","","Outro"],
            "Pressao_MCA": ["0","9,9","10","-1","5 mca","x","3","1"],
            "Data": ["23/12/2026"]*7 + ["22/12/2026"]})
        linhas, sem = dados.baixas(df, DIA)
        self.assertEqual([r["Medições"] for r in linhas], [2, 1])
        self.assertEqual(linhas[0]["Mínima (mca)"], 0)
        self.assertEqual(sem, 1)

    def test_concentracoes(self):
        linhas = []
        for cidade in ("Teresina","Timon","Floriano"):
            for i, codigo in enumerate(("146003","146008","146003","146005","146008")):
                linhas.append({"Cidade": cidade, "Bairro": "Centro", "Matrícula": "1", "Latitude": -5.1,
                               "Longitude": -42.7, "Nº da O.S": str(i), "Serviço Executado": codigo,
                               "Dt. Emissão": "23/12/2026" if i < 4 else "22/12/2026"})
        grupos = dados.contextos(pd.DataFrame(linhas), DIA, lambda c, *a: c)
        self.assertEqual(set(grupos), {"THE C001", "TIM C001", "API C001"})
        self.assertTrue(all(c["quantidade"]==3 for c in grupos.values()))
        vinculos = [{"chave":"Teresina","evento_id":"1"}, {"chave":"Timon","evento_id":"2"}]
        fichas = {"1":{"status":"Concluído"}, "2":{"status":"Em Andamento"}}
        for revisar in (True, False):
            resultado = dados.classificar(grupos, vinculos, fichas, lambda *a, **k: revisar)
            self.assertEqual(list(map(len, resultado)), [int(not revisar), 1, int(revisar)])

    def test_recuperacao_por_sessao(self):
        registros = {("u","Cidade"):[{"Bairro":"A","Status":"Em recuperação"},
                                     {"Bairro":"A","Status":"Concluído"},
                                     {"Bairro":"B","Status":"Em recuperação"},
                                     {"Bairro":"B","Status":"Em execução"}],
                     ("outro","Cidade"):[{"Bairro":"C","Status":"Em recuperação"}]}
        self.assertEqual([r["Bairro"] for r in dados.recuperacao(registros,"u")], ["A"])

    def test_eventos(self):
        df = pd.DataFrame({"Status":["Em andamento","Programado","Finalizado","Cancelado"],
                           "Protocolo":list("abcd"),"Cidade":"X","Serviço":"Y","Início":""})
        self.assertEqual([e["Protocolo"] for e in dados.em_andamento(df)], ["a"])


class Sessao(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class Menu(unittest.TestCase):
    def setUp(self):
        st = self.st = MagicMock()
        st.session_state = Sessao(perfil="admin", prisma_usuario_id="ana")
        st.cache_data = st.fragment = lambda **kw: lambda fn: fn
        st.columns.side_effect = lambda n, **kw: [MagicMock() for _ in range(n if isinstance(n, int) else len(n))]
        st.button.return_value = st.toggle.return_value = False
        auth = MagicMock()
        auth.tem_acesso_modulo.return_value = True
        contexto = patch.dict(sys.modules, {"streamlit":st, "auth":auth,"prisma_manutencao":MagicMock()})
        contexto.start()
        self.addCleanup(contexto.stop)
        self.menu = importlib.import_module("lab23_menu")
        self.painel = importlib.import_module("lab23_situacao")

    def test_menu_com_e_sem_painel(self):
        with patch.object(self.painel, "_consultar", return_value=({}, {}, {})) as consulta:
            self.menu.exibir(False)
            consulta.assert_not_called()
            self.menu.exibir(True)
            consulta.assert_called_once()
            self.assertEqual(self.st.popover.call_count, 6)
            self.assertEqual(self.st.page_link.call_count, 6)
            self.st.session_state["perfil"] = "usuario"
            self.painel.painel({"1":"pressao"})
            consulta.assert_called_once()

    def test_isolamento_de_falha(self):
        with patch.object(self.painel, "_ler", side_effect=[([{"Pendência":"x"}],"12:00"), RuntimeError()]) as ler:
            with self.assertLogs(level="ERROR"):
                valores, _, _ = self.painel._consultar({"1","10"}, "ana", datetime.now(), 1)
            self.assertEqual(set(valores), {"minhas"})
            self.assertEqual(ler.call_count, 2)
            self.assertEqual(ler.call_args_list[0].args[2], "ana")
