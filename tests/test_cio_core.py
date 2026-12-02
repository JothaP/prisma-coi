import unittest
from datetime import date
import pandas as pd
from cio_core import complaints, pressure, events, supervisor

REF = date(2026, 11, 30)
START = date(2026, 11, 1)

def frame(rows, cols):
    return pd.DataFrame(rows, columns=cols)

class TestCIO(unittest.TestCase):
    def test_convergence(self):
        os = frame([["Mun","Área A",str(i),"30/11/2026"] for i in range(4)],
                   ["municipio","localidade","os","data"])
        c,n,ok = complaints(os,REF,START,True)
        self.assertTrue(ok)
        self.assertEqual(n,0)
        self.assertEqual(c.iloc[0]["reclamacoes"],4)
        readings = frame([["MUN","AREA A","L1","30/11/2026 22:30", "7,2"],
                          ["Mun","Área A","L1","01/12/2026 01:00", "20"]],
                         ["municipio","localidade","logger","data","pressao"])
        p,_ = pressure(readings,REF)
        self.assertEqual(p.iloc[0]["abaixo"],1)
        e,_ = events(frame([["Mun","Área A","E1","30/11/2026"]],["municipio","localidade","evento","data"]),REF)
        result = supervisor(c,p,e)
        self.assertEqual(result.iloc[0]["prioridade"],"Priorizar investigação")
        self.assertEqual(len(result),1)

    def test_incomplete_history_and_duplicate(self):
        os = frame([["M","A","1","30/11/2026"]]*2,["municipio","localidade","os","data"])
        c,_,ok = complaints(os,REF,START,False)
        self.assertFalse(ok)
        self.assertEqual(c.iloc[0]["reclamacoes"],1)
        self.assertEqual(c.iloc[0]["status_reclamacoes"],"Histórico não validado")

    def test_stale_pressure_is_not_current_signal(self):
        d = frame([["M","A","L1","27/11/2026 12:00",2]],["municipio","localidade","logger","data","pressao"])
        p,_ = pressure(d,REF)
        self.assertEqual(p.iloc[0]["recentes"],0)
        self.assertEqual(p.iloc[0]["abaixo"],0)

    def test_event_only_without_other_sources(self):
        c,_,_ = complaints(frame([],["municipio","localidade","os","data"]),REF,START,False)
        p,_ = pressure(frame([],["municipio","localidade","logger","data","pressao"]),REF)
        e,_ = events(frame([["M","A","E1","30/11/2026"]],["municipio","localidade","evento","data"]),REF)
        result = supervisor(c,p,e)
        self.assertEqual(result.iloc[0]["prioridade"],"Evento registrado")
        self.assertTrue(pd.isna(result.iloc[0]["reclamacoes"]))

    def test_conflicting_os_blocks_baseline(self):
        d = frame([["M","A","1","30/11/2026"],["M","B","1","30/11/2026"]],["municipio","localidade","os","data"])
        c,n,ok = complaints(d,REF,START,True)
        self.assertFalse(ok)
        self.assertEqual(n,2)
        self.assertTrue(c.empty)

if __name__ == "__main__":
    unittest.main()
