import unittest
import pandas as pd
from ior_diagnostico import analisar, diagnosticar, distribuir, evolucao


def serie(v,offset=0):
    datas=pd.date_range('2026-10-01 18:00',periods=len(v),freq='D')+pd.Timedelta(minutes=offset)
    return pd.DataFrame({'data':datas,'pressao':v})


def campo(v):
    return pd.DataFrame({'mat':list('abcabc'),'dia':pd.date_range('2026-09-01 18:00',periods=6,freq='D'),'mca':[v]*6})


class Motor(unittest.TestCase):
    def test_lacunas(self):
        r,i,h=analisar({'A':serie([0,1,2]),'B':serie([0,1,2],5)})
        self.assertEqual(i['comparaveis'],0)
        self.assertIsNone(r[0]['Tempo em baixa (%)'])
        self.assertEqual(h,18)

    def test_contraste(self):
        _,i,_=analisar({'A':serie([0,4,6]),'B':serie([10,9,12],2)})
        self.assertEqual((i['contraste'],i['juntas']),(2,1))

    def test_duracao(self):
        d=serie([0,4,10,5])
        d.data=pd.to_datetime(['2026-01-01 12:00','2026-01-01 12:05','2026-01-01 12:10','2026-01-01 15:00'])
        r,_,_=analisar({'A':d})
        self.assertEqual(r[0]['Retorno mediano (min)'],10)
        self.assertEqual(r[0]['Min em baixa'],10)

    def test_pares(self):
        self.assertEqual(evolucao(campo(12),campo(7))[2],-5)
        self.assertIsNone(evolucao(campo(12),campo(7).assign(mat='x'))[2])
        self.assertIsNone(evolucao(campo(12),campo(7).assign(dia=lambda d:d.dia.dt.normalize()))[2])

    def test_divergencia(self):
        _,info,h=analisar({'A':serie([12,13])})
        a,d=diagnosticar(campo(5),3,1,0,info,h,-3,False,False,None)
        self.assertTrue(d)
        self.assertLessEqual(len(a),3)
        self.assertTrue(any('poucas' in x[1] for x in a))

    def test_espacial(self):
        c=pd.DataFrame({'latitude':[-5.],'longitude':[-42.8]})
        cad=pd.DataFrame({'MUNICIPIO':['THE']*4,'IDENTIFICACAO_ATIVO':list('ABCD'),'LATITUDE':[-5.]*4,'LONGITUDE':[-42.801,-42.802,-42.803,-42.796]})
        op=[{'Identificação':k,'Distância mínima (m)':100*(i+1)} for i,k in enumerate('ABCD')]
        self.assertEqual([x['Identificação'] for x in distribuir(op,cad,c,'THE')][:2],['A','D'])
