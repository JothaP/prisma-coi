from copy import deepcopy
from datetime import date
from importlib import import_module
import sys
import unittest
import pandas as pd
from unittest.mock import MagicMock, patch


def ponto(**dados):
    item = {"Bairro":"Gurupi", "Ativo":"THE-123", "Equipe":"Serviços",
            "Local informado":"Gurupi","Problema":"Vazamento","Status":"Em execução",
            "Direcionamento":"Sondagem", "Atualização":"25/12/2026 09:30"}
    return item | dados


class Compartilhado(unittest.TestCase):
    def setUp(self):
        self.st=MagicMock()
        self.st.session_state={"prisma_usuario_id":"a","usuario_logado":"Ana"}
        self.st.cache_data=self.st.fragment=lambda **kw: lambda fn:fn
        self.auth=MagicMock()
        self.backend=MagicMock()
        self.backend.ErroPRISMA=RuntimeError
        self.banco=dict(revisao=0,geracao=0,municipios={})
        def tabela(nome,method="GET",params=None,payload=None,**kwargs):
            self.assertEqual(nome,"prisma_m9_direcionamento")
            self.assertEqual(params["id"],"eq.1")
            if method=="GET":
                return [deepcopy(self.banco)]
            self.assertEqual(method,"PATCH")
            if params["revisao"]!="eq."+str(self.banco["revisao"]):
                return []
            self.banco.update(deepcopy(payload))
            return [{"revisao":self.banco["revisao"]}]
        self.backend._tabela.side_effect=tabela
        geo=MagicMock()
        geo.normalizar_texto=lambda s:s.upper()
        ctx=patch.dict(sys.modules,{"streamlit":self.st,"auth":self.auth,
            "prisma_backend":self.backend,"farol_eventos_relatorio_integrado":geo,
            "alertas_farol":MagicMock()})
        ctx.start()
        self.addCleanup(ctx.stop)
        self.dados=import_module("direcionamento_dados")
        self.dados.sinais_compartilhados.clear=MagicMock()
        self.m=import_module("direcionamento_supabase")
        self.central=import_module("alertas_direcionamento")

    def pontos(self,cidade="THE"):
        return self.m.Pontos(self.m.ler(),cidade,{"Gurupi":{"os":2,"baixas":1}})

    def test_dois_usuarios(self):
        a=self.pontos()
        a.aplicar([ponto()],"Comunicado")
        self.st.session_state={"prisma_usuario_id":"b","usuario_logado":"Bia"}
        b=self.pontos()
        self.assertEqual(b[0]["Responsável"],"Ana")
        b.aplicar([dict(b[0],Status="Concluído",Resolução="Consertado")],"Resolução")
        self.st.session_state={"prisma_usuario_id":"a","usuario_logado":"Ana"}
        r=self.pontos()[0]
        self.assertEqual(r["Resolução"],"Consertado")
        self.assertEqual([m["autor"] for m in r["_historico"]],["Ana","Bia"])
        self.assertEqual(r["_id"],a[0]["_id"])
        self.assertEqual(self.pontos("TIM"),[])

    def test_conflito_de_versao(self):
        a,b=self.pontos(),self.pontos()
        a.aplicar([ponto()],"Comunicado")
        with self.assertRaises(ValueError):
            b.aplicar([ponto(Equipe="Outra")],"Comunicado")
        self.assertEqual(self.pontos()[0]["Equipe"],"Serviços")
        with self.assertRaises(ValueError):
            self.m.gravar(b.estado,{},limpar=True)

    def test_migrar_sem_duplicar_ou_sobrescrever(self):
        locais={("a","THE"):[ponto()],("b","THE"):[ponto(Equipe="Outra")]}
        self.st.session_state["pd_comunicados"]=locais
        self.m.migrar_sessao(self.m.ler(),"Pendente")
        self.assertTrue(locais["b","THE"])
        locais["a","THE"]=[ponto(),ponto(Equipe="Outra")]
        conflitos=self.m.migrar_sessao(self.m.ler(),"Pendente")
        self.assertEqual(len(conflitos),1)
        self.assertEqual(self.banco["revisao"],1)
        self.assertEqual(len(self.pontos()),1)
        self.m.gravar(self.m.ler(),{},limpar=True)
        self.m.migrar_sessao(self.m.ler(),"Pendente")
        self.assertFalse(self.pontos())
        self.assertTrue(locais["a","THE"])

    def test_permissoes(self):
        a=self.pontos()
        self.auth.pode_executar_acao.return_value=False
        with self.assertRaises(ValueError):
            a.aplicar([ponto()],"Comunicado")
        self.auth.tem_acesso_modulo.return_value=False
        with self.assertRaises(ValueError):
            self.m.ler()
        self.assertFalse(self.banco["municipios"])

    def test_falha_banco_preserva_sessao(self):
        estado=self.m.ler()
        self.st.session_state["pd_comunicados"]={("a","THE"):[ponto()]}
        self.backend._tabela.side_effect=RuntimeError()
        with self.assertRaises(RuntimeError):
            self.m.migrar_sessao(estado,"Pendente")
        self.assertEqual(self.st.session_state["pd_comunicados"]["a","THE"],[ponto()])

    def test_sinais_compartilhados(self):
        estado={}
        chave=("THE","Gurupi")
        dia=date(2026,12,25)
        reg={"THE":[ponto(Status="Concluído",Atualização="25/12/2026 09:31:00",
                           _base=dict(dia="25/12/2026",os=2,baixas=1))]}
        self.central.atualizar(estado,{chave:(set(),2,1)},reg,dia,10)
        self.assertFalse(estado["pendentes"])
        self.central.atualizar(estado,{chave:(set(),3,1)},reg,dia,20)
        self.assertIn(chave,estado["pendentes"])
        self.central.atualizar(estado,{chave:(set(),3,1)},{"THE":[ponto()]},dia,30)
        self.assertFalse(estado["pendentes"])

    def test_revisao_comunicado(self):
        import ast
        from pathlib import Path
        pagina=Path(__file__).resolve().parents[1]/"pages/9_Painel_de_Direcionamento.py"
        arvore=ast.parse(pagina.read_text())
        arvore.body=[n for n in arvore.body if isinstance(n,ast.FunctionDef) and n.name in
                     {"combinar_pontos","salvar_item","iniciar_direcionamento"}]
        funcoes=vars(self.m).copy()
        exec(compile(arvore,str(pagina),"exec"),funcoes)
        pontos=self.pontos()
        pontos.aplicar([ponto(),ponto(Ativo="THE-234")],"Comunicado")
        linhas=pd.DataFrame([dict(self.m.conteudo(r),_id=r["_id"]) for r in pontos])
        linhas.at[0,"Equipe"]="Validação"
        pontos.aplicar(linhas.to_dict("records"),"Revisão")
        self.assertEqual(len(pontos[0]["_historico"]),2)
        self.assertEqual(len(pontos[1]["_historico"]),1)
        itens=list(pontos)
        funcoes["salvar_item"](itens,0,"Validação","Concluído","Sondagem","Feito")
        pontos.aplicar(itens,"Resolução")
        pontos.aplicar(funcoes["combinar_pontos"](pontos,[ponto()],"agora"),"Comunicado")
        self.assertEqual(self.pontos()[0]["Resolução"],"Feito")
        self.assertEqual(len(self.pontos()),2)
