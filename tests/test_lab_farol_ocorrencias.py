import ast
import importlib
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd

from lab_farol_nucleo import atualizar, revisar, salvar, situacao
import lab23_farol as motor

RAIZ = Path(__file__).resolve().parents[1]
DIA = date(2026,12,24)
DADOS = dict(titulo="A",status="Em Andamento",descricao="Registro original",direcionamento="Manobra")


def criar(fichas, g, campos=DADOS):
    return salvar(fichas,g,None,campos,situacao(fichas,g)[1],"Analista","08:00")


class Ocorrencias(unittest.TestCase):
    def setUp(self):
        self.st=MagicMock()
        self.st.session_state={"prisma_usuario_id":"a"}
        self.st.dialog=lambda *a,**kw: lambda f:f
        self.backend=MagicMock()
        self.backend.ErroPRISMA=RuntimeError
        with patch.dict(sys.modules,{"streamlit":self.st,"auth":MagicMock(),"prisma_backend":self.backend}):
            self.ui=importlib.import_module("lab_farol_ocorrencias")
        self.a,self.b=self.grupos([0,10,20,1200,1210,1220]).values()
        self.unido=next(iter(self.grupos([0,10,20,1200,1210,1220,600]).values()))

    def grupos(self, distancias):
        pontos = pd.DataFrame([{"Cidade":"TERESINA","Bairro":"A" if d<1000 else "B",
           "Latitude":-5.1,"Longitude":-42.8+d/110900, "Serviço Executado":"146003" if i%2 else "146008",
           "Nº da O.S":str(i+1),"Matrícula":str(i+1),"Status OS":["Cancelado","Finalizado","Aberto"][i%3]}
           for i,d in enumerate(distancias)])
        return self.ui.montar_grupos(*motor.criar_concentracoes(pontos))

    def test_ponte_de_600_m(self):
        fichas=criar(criar({},self.a),self.b,dict(DADOS,titulo="B",status="Concluído"))
        unidas=atualizar(fichas,{"THE C001":self.unido},"09:00")
        self.assertEqual(fichas,unidas)
        ids,livres=situacao(unidas,self.unido)
        self.assertEqual(ids,list(fichas))
        self.assertEqual(livres,["TERESINA · 7"])
        self.assertEqual(len(self.unido["os"]),7)
        atribuidas=salvar(unidas,self.unido,ids[0],DADOS,livres,"Ana","10:00")
        self.assertEqual(len(atribuidas[ids[0]]["os"]),4)
        self.assertEqual(atribuidas[ids[1]],unidas[ids[1]])
        with self.assertRaises(ValueError):
            salvar(atribuidas,self.unido,None,DADOS,livres,"Ana","10:01")

    def test_consolidar(self):
        fichas=criar(criar({},self.a),self.b)
        a,b=fichas
        novas=revisar(fichas,self.unido,a,"Ana","10:20",True)
        self.assertEqual(novas[b]["incorporada"],a)
        self.assertEqual(novas[b]["historico"][:-1],fichas[b]["historico"])
        self.assertEqual(len(novas[a]["os"]),6)
        self.assertEqual(situacao(novas,self.unido)[0],[a])

    def test_crescimento_e_renumeracao(self):
        fichas=criar({},self.a)
        i=next(iter(fichas))
        g=self.grupos([0,10,20,30,40,50,60,70,80])
        novas=atualizar(fichas,{"THE C037":next(iter(g.values()))},"11:00")
        self.assertEqual(len(novas[i]["os"]),9)
        self.assertEqual(len(novas[i]["origem"]),3)
        self.assertEqual(novas[i]["descricao"],DADOS["descricao"])
        self.assertEqual(novas,atualizar(novas,g,"11:10"))

    def test_concluida(self):
        fichas=criar({},self.a,dict(DADOS,status="Concluído"))
        i=next(iter(fichas))
        g={"A":self.unido}
        self.assertEqual(atualizar(fichas,g,"10:00"),fichas)
        livres=situacao(fichas,self.unido)[1]
        self.assertEqual(len(livres),4)
        ignoradas=revisar(fichas,self.unido,i,"Ana","11:00")
        self.assertFalse(situacao(ignoradas,self.unido)[1])
        novas=criar(fichas,self.unido)
        self.assertEqual(len(novas),2)
        self.assertEqual(novas[i],fichas[i])
        reaberta=salvar(fichas,self.unido,i,DADOS,livres,"Ana","12:00")
        self.assertFalse(reaberta[i]["data_finalizacao"])
        self.assertEqual(len(reaberta[i]["os"]),7)

    def test_simulacao_isolada(self):
        sim=self.ui.Painel(DIA,{"A":self.a},True)
        sim.gravar(criar({},self.a))
        novo=self.ui.Painel(DIA,{"A":self.unido},True)
        self.assertEqual(novo.rev,2)
        self.assertFalse(self.ui.Painel(date(2026,12,23),{},True).fichas)
        self.backend._tabela.assert_not_called()

    def test_edicao_concorrente(self):
        self.backend._tabela.side_effect=[[{"revisao":7,"fichas":{}}],[]]
        painel=self.ui.Painel(DIA,{"A":self.a})
        with self.assertRaises(ValueError):
            painel.gravar(criar({},self.a))
        chamada=self.backend._tabela.call_args
        self.assertEqual(chamada.args[0],"lab_farol_ocorrencias")
        self.assertEqual(chamada.kwargs["params"]["revisao"],"eq.7")
        self.assertEqual(chamada.kwargs["params"]["dia"],"eq.2026-12-24")
        self.assertEqual(painel.rev,7)

    def test_clone(self):
        def funcoes(nome):
            return {n.name:ast.dump(n) for n in ast.parse((RAIZ/"pages"/nome).read_text()).body if isinstance(n,ast.FunctionDef)}
        real=funcoes("3_Farol_Operacional.py")
        clone=funcoes("Ambiente_de_Teste.py")
        for nome in ["criar_concentracoes","filtrar_servicos_farol","distancia_metros"]:
            self.assertEqual(clone[nome],real[nome])
        codigo=(RAIZ/"pages/Ambiente_de_Teste.py").read_text()
        for trecho in ("limpar_dados_operacionais","publicar_novas_concentracoes","upsert_pontos","continuar_vinculo_automaticamente","popup_acompanhamento_farol","aba.update(","add_worksheet(","lab23_menu","farol_acomp_supabase_backend"):
            self.assertNotIn(trecho,codigo)

    def test_decisao_parcial_persiste(self):
        primeiro=salvar({},self.unido,None,DADOS,self.a["os"],"Ana","08:00")
        self.assertEqual(atualizar(primeiro,{"A":self.unido},"09:00"),primeiro)
        self.assertEqual(len(situacao(primeiro,self.unido)[1]),4)

    def test_cartao_fusao_e_historico(self):
        self.st.button.return_value=False
        self.st.columns.side_effect=lambda cols: [MagicMock() for _ in range(cols if isinstance(cols,int) else len(cols))]
        sim=self.ui.Painel(DIA,{"A":self.unido},True)
        sim.gravar(criar(criar({},self.a),self.b,dict(DADOS,status="Concluído")))
        sim=self.ui.Painel(DIA,{"A":self.unido},True)
        sim.cartao("A")
        self.assertEqual(len(self.st.dataframe.call_args.args[0]),1)
        self.assertIn("Ficha 002",self.st.dataframe.call_args.args[0][0])
        self.st.text_input.return_value=""
        self.st.selectbox.return_value="Todas"
        sim.lista()
        self.st.form_submit_button.return_value=False
        self.ui.ficha(sim,"A",next(iter(sim.fichas)))
        self.backend._tabela.assert_not_called()
