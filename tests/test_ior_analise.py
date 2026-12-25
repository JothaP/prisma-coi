import unittest
import pandas as pd
from ior_core import instante
from ior_analise import associar,serie


class Analise(unittest.TestCase):
    def test_sobreposicao(self):
        r=pd.DataFrame(dict(bairro=['A']*4,emitido_em=[instante(f'01/08/2026 {h}:00') for h in [10,11,12,13]]))
        e=pd.DataFrame([dict(inicio=r.emitido_em[0],fim=r.emitido_em[1],ate=r.emitido_em[2],bairros_reconhecidos={'A'})]*2)
        totais,counts=associar(r,e)
        self.assertEqual(totais.tolist(),[1,0,1,2])
        self.assertEqual(counts.tolist(),[2,2])
        self.assertEqual(serie(r,'2026-08-01','2026-08-02').tolist(),[4,0])
        e.at[0,'bairros_reconhecidos']=set()
        self.assertEqual(associar(r,e.iloc[:1])[0].tolist(),[1,3,0,0])
