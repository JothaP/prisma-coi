import unittest
from datetime import date
import pandas as pd
from ior_core import FUSO,EV_COLS
from ior_focos import centros,atribuir,limite,referencia
from ior_territorio import calcular
from ior_incremental import diferencas


class Focos(unittest.TestCase):
    def setUp(self):
        self.b=pd.DataFrame(dict(emitido_em=pd.date_range('2026-12-18',periods=6,tz=FUSO),
            matricula=list('abcdef'),bairro='A',latitude=-5.09,longitude=[-42.8001,-42.7999,-42.8,-42.796,-42.7961,-42.7962]))
        self.m=pd.DataFrame(dict(dia=pd.to_datetime([]),mat=[],mca=[],latitude=[],longitude=[],bairro=[]))
        self.a,self.f=date(2026,11,27),date(2026,12,24)

    def test_divisa(self):
        c=centros(self.b,self.m,self.f,self.a)
        self.assertEqual(len(c),2)
        g=atribuir(self.b,c)
        self.assertEqual(g.value_counts().tolist(),[3,3])
        self.assertEqual(limite(c,g.iloc[0])[0],limite(c,g.iloc[0])[-1])
        self.assertTrue(g.equals(atribuir(self.b.copy(),c)))
        z=calcular(self.b,self.m,None,self.a,self.f,c)
        self.assertEqual(z.os.sum(),6)
        self.assertTrue(z.confianca.eq('Preliminar').all())

    def test_semana(self):
        t=referencia(self.b.emitido_em,self.a,self.f)
        self.assertEqual(len(t),3)
        self.assertEqual(t[0]['O.S. esperadas'],0)
        self.assertFalse(referencia(self.b.emitido_em,date(2026,8,1),self.f))
        self.assertFalse(referencia(self.b.emitido_em,self.a,date(2026,12,25)))

    def test_previa(self):
        anterior=pd.DataFrame({'id':['a','b','c'],'status':['1','2','3']}).reindex(columns=EV_COLS)
        lote=anterior.copy()
        lote.loc[1,'status']='4'
        lote.loc[2,'id']='d'
        x=diferencas(anterior,lote,'eventos')
        self.assertEqual((len(x['novos']),len(x['alterados']),x['inalterados']),(1,1,1))
        self.assertEqual(diferencas(lote,lote,'eventos')['inalterados'],3)
        with self.assertRaises(ValueError):
            diferencas(anterior,pd.concat([lote,lote]),'eventos')
