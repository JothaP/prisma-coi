import unittest
import pandas as pd
from datetime import date
from ior_indicadores import campo,avaliar,agrupado
from ior_core import instante,coordenadas_validas


class Indicadores(unittest.TestCase):
    def test_m1(self):
        linhas=[['Data','Pressão_MCA','Município','Matrícula','Bairro','Lat','Lon'],
                ['2026-08-02','0','','1','Gurupi','',''],
                ['02/08/2026','8,5','Teresina','2','Gurupi','-5,1','-42,8'],
                ['02/08/2026','','Teresina','3','Gurupi'],
                ['02/08/2026','6','Timon','4','Centro']]
        m,invalidas=campo(linhas,'TERESINA')
        self.assertEqual(m.mca.tolist(),[0,8.5])
        self.assertEqual(m.dia.dt.month.tolist(),[8,8])
        self.assertEqual(len(coordenadas_validas(m,'TERESINA')),1)
        self.assertEqual(invalidas,1)
        with self.assertRaises(ValueError):
            campo([['Data']],'TERESINA')

    def test_janelas(self):
        def h(n):
            return instante(f'03/08/2026 {n:02d}:00')
        e=pd.DataFrame([dict(id='A',inicio=h(10),fim=h(12),ate=h(14),bairros_reconhecidos={'X'})])
        r=pd.DataFrame(dict(bairro=['X']*7,emitido_em=[h(x) for x in [7,8,9,10,12,14,17]]))
        def calc(ev):
            return avaliar(ev,r,date(2026,8,1),date(2026,8,5),ev)
        self.assertEqual(calc(e).iloc[0].tolist()[:5],[3,2,1,1,'Redução'])
        duplo=pd.concat([e,e.assign(id='B')],ignore_index=True)
        out=calc(duplo)
        self.assertTrue(out.Comportamento.eq('Inconclusiva').all())
        self.assertEqual(agrupado(duplo.join(out,on='id').assign(tipo='Rede',horas=2),'tipo')['O.S. distintas'].iloc[0],2)
