"""Testes da Análise de Faixa Operacional de loggers."""
import unittest

import pandas as pd

from logger_faixa_operacional_core import analisar_faixa_operacional


def historico_base():
    linhas = []
    for dia in range(1, 6):
        for idx in range(20):
            linhas.append({
                "data": pd.Timestamp(2026, 11, dia, 8, 0) + pd.Timedelta(minutes=idx * 5),
                "pressao": 12.0 + (idx % 7),
            })
    # Três quedas com recuperação observada em intervalos de 20 minutos.
    for dia in range(6, 9):
        inicio = pd.Timestamp(2026, 11, dia, 8, 0)
        linhas.extend([
            {"data": inicio, "pressao": 5.0},
            {"data": inicio + pd.Timedelta(minutes=10), "pressao": 8.0},
            {"data": inicio + pd.Timedelta(minutes=20), "pressao": 13.0},
        ])
    return pd.DataFrame(linhas).sort_values("data").reset_index(drop=True)


class TesteFaixaOperacional(unittest.TestCase):
    def test_calcula_percentis_e_media_de_tres_recuperacoes(self):
        resultado = analisar_faixa_operacional(historico_base())
        self.assertEqual(resultado["status"], "Calculado")
        self.assertGreater(resultado["minimo"], 5.0)
        self.assertAlmostEqual(resultado["media"], historico_base()["pressao"].mean())
        self.assertLess(resultado["maximo"], 19.0)
        self.assertEqual(resultado["episodios_detectados"], 3)
        self.assertEqual(resultado["episodios_recuperados"], 3)
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 20.0)

    def test_lacuna_superior_a_trinta_minutos_invalida_recuperacao(self):
        dados = historico_base()
        dia = pd.Timestamp("2026-11-09 08:00")
        extra = pd.DataFrame([
            {"data": dia, "pressao": 4.0},
            {"data": dia + pd.Timedelta(minutes=45), "pressao": 15.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        self.assertEqual(resultado["episodios_incompletos"], 1)
        self.assertEqual(resultado["episodios_recuperados"], 3)

    def test_exige_25_medicoes_em_cinco_dias(self):
        resultado = analisar_faixa_operacional(historico_base().iloc[:12])
        self.assertEqual(resultado["status"], "Dados insuficientes")
        self.assertIsNone(resultado["minimo"])
        self.assertIsNone(resultado["media"])
        self.assertIsNone(resultado["tempo_medio_recuperacao_min"])

    def test_sem_tres_episodios_nao_exibe_media(self):
        dados = historico_base()
        # Mantém somente um episódio recuperado após o período-base.
        dados = dados.loc[
            (dados["data"].dt.day <= 5) | (dados["data"].dt.day == 6)
        ]
        resultado = analisar_faixa_operacional(dados)
        self.assertEqual(resultado["episodios_recuperados"], 1)
        self.assertIsNone(resultado["tempo_medio_recuperacao_min"])


if __name__ == "__main__":
    unittest.main()
