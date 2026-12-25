import unittest
from datetime import date
import pandas as pd
from ior_core import normalizar, bairros_evento, filtrar_eventos, instante, resumo_rec, proximos, contar_rec_eventos, REC_COLS, EV_COLS, FUSO, ler_eventos_csv, eventos_abastecimento

class TestIOR(unittest.TestCase):
    def test_nomes_inteiros(self):
        self.assertEqual(bairros_evento("Centro; São João (parcial)", ["CENTRO", "SAO JOAO", "JOAO"]), {"CENTRO", "SAO JOAO"})
        self.assertEqual(bairros_evento("CENTROLANDIA", ["CENTRO"]), set())

    def test_historico_versionado(self):
        registros = pd.DataFrame([
            ["id-01","TERESINA","THE-X","SERVICO","CANCELADO","2026-08-01T10:00:00-0300","","","BAIRRO A"],
            ["id-02","TERESINA","THE-Y","ESGOTO","CONCLUIDO","2026-08-02T10:00:00-0300","","2026-08-02T12:00:00-0300","BAIRRO B"],
        ], columns=EV_COLS)
        csv = registros.to_csv(index=False).encode("utf-8")
        lidos = ler_eventos_csv(csv)
        self.assertEqual(len(lidos), 2)
        self.assertEqual(lidos.iloc[0].inicio, instante("01/08/2026 10:00h"))
        self.assertTrue(pd.isna(lidos.iloc[0].fim))
        self.assertEqual(eventos_abastecimento(lidos).id.tolist(), ["id-01"])
        self.assertEqual(eventos_abastecimento(lidos).status.tolist(), ["CANCELADO"])
        with self.assertRaises(ValueError):
            ler_eventos_csv(pd.concat([registros, registros]).to_csv(index=False).encode("utf-8"))
        registros.loc[0, "inicio"] = "invalido"
        with self.assertRaises(ValueError):
            ler_eventos_csv(registros.to_csv(index=False).encode("utf-8"))

    def test_periodo_cancelado_associacao(self):
        e = pd.DataFrame([
            ["1","TERESINA","A","SERVICO","CONCLUIDO",instante("01/08/2026 10:00h"),pd.NaT,instante("01/08/2026 12:00h"),"BAIRRO A"],
            ["2","TERESINA","B","SERVICO","CANCELADO",instante("01/08/2026 10:00h"),pd.NaT,instante("01/08/2026 12:00h"),"BAIRRO A"],
            ["3","TERESINA","B","SERVICO","PENDENTE",instante("01/08/2026 10:00h"),pd.NaT,pd.NaT,"BAIRRO A"],
        ],columns=EV_COLS)
        r = pd.DataFrame([["1","x",instante("01/08/2026 11:00h"),"TERESINA","BAIRRO A","EXEC","FA",-5.1,-42.8],
                          ["2","x",instante("01/08/2026 13:00h"),"TERESINA","BAIRRO A","CANC","FA",-5.1,-42.8]],columns=REC_COLS)
        match = filtrar_eventos(e,date(2026,8,1),date(2026,8,1),"TERESINA","BAIRRO A",["BAIRRO A","BAIRRO B"])
        self.assertEqual(len(match),3)
        c = contar_rec_eventos(match,r)
        self.assertEqual(c.iloc[0],1)
        self.assertTrue(pd.isna(c.iloc[1]))
        self.assertTrue(pd.isna(c.iloc[2]))
        self.assertEqual(resumo_rec(r)["reincidentes"], 1)
        cad = pd.DataFrame([{"MUNICIPIO":"TERESINA","IDENTIFICACAO_ATIVO":"X","LATITUDE":-5.1,"LONGITUDE":-42.8,"ID_LOGGER":"L"}])
        p = proximos(cad,r,"TERESINA")
        self.assertEqual(p.iloc[0]["Reclamações no raio"],2)

if __name__ == "__main__":
    unittest.main()
