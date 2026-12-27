import unittest
import pandas as pd
from ior_parecer import nomes_setores,participacao,quantidade,tratativa,sintetizar


class Parecer(unittest.TestCase):
    def test_bairros(self):
        os=pd.DataFrame({'zona':['1']*3,'bairro':['A','B','A']})
        m=pd.DataFrame({'zona':['1','2'],'bairro':['C','D'],'mca':[0,10]})
        self.assertEqual(list(nomes_setores(os,m,['1','2','3'])),['A','D','Setor sem dados atuais'])
        t=participacao(os,m.iloc[:1])
        self.assertEqual(t.loc['A','Participação'],'67%')
        self.assertEqual(t.loc['C','O.S.'],0)
        self.assertEqual(t.loc['C','Abaixo de 10 mca'],1)

    def test_sintese(self):
        a=[(2,'Possível deficiência de carga recorrente','base','ação'),(2,'Possível transição de pressão','base','ação')]
        titulo,texto=sintetizar(a,7,{},16,10,14)
        self.assertIn('14 imóveis',texto)
        self.assertIn('07h e 08h',texto)
        self.assertIn('divergentes',tratativa(a,7)[1])
        self.assertEqual(quantidade(1),'1 dia')

    def test_inconclusivo(self):
        a=[(0,'Dados insuficientes para indicar uma causa','Sem padrão.','ação')]
        self.assertEqual(tratativa(a,None)[0],'Análise técnica')
