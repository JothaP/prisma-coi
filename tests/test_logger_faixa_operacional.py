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
    # Três quedas abaixo do P05; a recuperação só ocorre ao alcançar a média.
    episodios = [
        (6, [5.0, 8.0, 13.0, 16.0]),
        (7, [6.0, 9.0, 14.0, 16.0]),
        (8, [4.0, 10.0, 13.0, 15.0]),
    ]
    for dia, valores in episodios:
        inicio = pd.Timestamp(2026, 11, dia, 8, 0)
        for idx, pressao in enumerate(valores):
            linhas.append({
                "data": inicio + pd.Timedelta(minutes=idx * 10),
                "pressao": pressao,
            })
    return pd.DataFrame(linhas).sort_values("data").reset_index(drop=True)


class TesteFaixaOperacional(unittest.TestCase):
    def test_calcula_percentis_media_e_recuperacao_ate_media(self):
        dados = historico_base()
        resultado = analisar_faixa_operacional(dados)
        self.assertEqual(resultado["status"], "Calculado")
        self.assertGreater(resultado["minimo"], 5.0)
        self.assertAlmostEqual(resultado["media"], dados["pressao"].mean())
        self.assertLess(resultado["maximo"], 19.0)
        self.assertEqual(resultado["episodios_detectados"], 3)
        self.assertEqual(resultado["episodios_recuperados"], 3)
        self.assertEqual(resultado["tempos_recuperacao"], [30.0, 30.0, 30.0])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 30.0)
        self.assertAlmostEqual(resultado["tempo_mediano_recuperacao_min"], 30.0)

    def test_recuperacao_nao_termina_ao_retornar_apenas_ao_p05(self):
        dados = historico_base()
        resultado = analisar_faixa_operacional(dados)
        primeiro = resultado["episodios"][0]
        # A pressão já havia superado o P05 aos 20 min, mas só alcançou a média aos 30.
        self.assertEqual(primeiro["tempo_recuperacao_min"], 30.0)
        self.assertEqual(primeiro["status"], "Recuperado até a média padrão")

    def test_quantifica_frequencia_e_intensidade_das_quedas(self):
        resultado = analisar_faixa_operacional(historico_base())
        self.assertEqual(resultado["episodios_detectados"], 3)
        self.assertGreater(resultado["medicoes_abaixo_minimo"], 3)
        self.assertGreater(resultado["percentual_medicoes_abaixo_minimo"], 0)
        self.assertEqual(resultado["menor_pressao_observada"], 4.0)
        self.assertGreater(resultado["profundidade_media_quedas_mca"], 0)
        self.assertEqual(
            [ep["menor_pressao"] for ep in resultado["episodios"]],
            [5.0, 6.0, 4.0],
        )

    def test_lacuna_superior_a_trinta_minutos_interrompe_episodio(self):
        dados = historico_base()
        inicio = pd.Timestamp("2026-11-09 08:00")
        extra = pd.DataFrame([
            {"data": inicio, "pressao": 4.0},
            {"data": inicio + pd.Timedelta(minutes=45), "pressao": 15.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        self.assertEqual(resultado["episodios_incompletos"], 1)
        self.assertEqual(resultado["episodios"][-1]["status"],
                         "Inconclusivo — lacuna superior a 30 minutos")
        self.assertEqual(resultado["episodios_recuperados"], 3)

    def test_episodio_sem_retorno_no_fim_do_historico_e_inconclusivo(self):
        dados = historico_base()
        inicio = pd.Timestamp("2026-11-09 08:00")
        extra = pd.DataFrame([
            {"data": inicio, "pressao": 4.0},
            {"data": inicio + pd.Timedelta(minutes=10), "pressao": 7.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        self.assertEqual(resultado["episodios"][-1]["status"],
                         "Sem retorno à média até o fim do histórico")
        self.assertEqual(resultado["episodios_incompletos"], 1)

    def test_exige_25_medicoes_em_cinco_dias(self):
        resultado = analisar_faixa_operacional(historico_base().iloc[:12])
        self.assertEqual(resultado["status"], "Dados insuficientes")
        self.assertIsNone(resultado["minimo"])
        self.assertIsNone(resultado["media"])
        self.assertIsNone(resultado["tempo_medio_recuperacao_min"])

    def test_exige_tres_episodios_recuperados_para_resumo_temporal(self):
        dados = historico_base()
        dados = dados.loc[
            (dados["data"].dt.day <= 5) | (dados["data"].dt.day == 6)
        ]
        resultado = analisar_faixa_operacional(dados)
        self.assertEqual(resultado["episodios_recuperados"], 1)
        self.assertIsNone(resultado["tempo_medio_recuperacao_min"])
        self.assertEqual(resultado["episodios_detectados"], 1)


if __name__ == "__main__":
    unittest.main()
