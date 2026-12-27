import unittest
import pandas as pd
from datetime import date
from ior_territorio import calcular,celulas
from ior_core import FUSO


class Territorio(unittest.TestCase):
    def test_fronteira_e_pressao(self):
        datas=pd.date_range('2026-12-19',periods=6,tz=FUSO)
        b=pd.DataFrame(dict(emitido_em=datas,matricula=list('abcdef'),bairro=['A','B']*3,latitude=-5.101,longitude=-42.801))
        m=pd.DataFrame(dict(dia=datas.tz_localize(None),mat=list('abcdef'),bairro='C',latitude=-5.14,longitude=-42.805,mca=[0,4,7,9,10,12]))
        z=calcular(b,m,None,date(2026,11,27),date(2026,12,24))
        self.assertEqual(len(z),2)
        zona=z.loc[celulas(b).iloc[0]]
        self.assertTrue(zona.emerge)
        self.assertEqual(zona.os,6)
        self.assertTrue(pd.isna(zona.freq))
        self.assertEqual(zona.nome,'Setor com empate')
        agua=z.loc[celulas(m).iloc[0]]
        self.assertTrue(agua.recorrente)
        self.assertEqual(agua.baixas,4)
        self.assertEqual(agua.zeros,1)
        self.assertEqual(agua.os,0)
        self.assertFalse(calcular(b,m.iloc[:1],None,date(2026,12,24),date(2026,12,24)).recorrente.any())
