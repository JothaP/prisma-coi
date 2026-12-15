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


def historico_com_criticidade():
    linhas = []
    # Amostra normal ampla para manter o P05 próximo de 20 mca.
    for dia in range(1, 8):
        for idx in range(200):
            linhas.append({
                "data": pd.Timestamp(2026, 11, dia, 0, 0) + pd.Timedelta(minutes=5 * idx),
                "pressao": 20.0 + (idx % 20),
            })

    eventos = [
        (8, [15.0, 4.0, 0.0, 0.0, 15.0, 35.0]),
        (9, [15.0, 5.0, 0.0, 0.0, 15.0, 35.0]),
        (10, [15.0, 9.0, 0.0, 0.0, 15.0, 35.0]),
        (11, [15.0, 7.0, 15.0, 35.0]),
        (12, [15.0, 8.0, 15.0, 35.0]),
        (13, [15.0, 9.0, 15.0, 35.0]),
        (14, [15.0, 6.0, 15.0, 35.0]),
        (15, [15.0, 5.0, 15.0, 35.0]),
    ]
    for dia, valores in eventos:
        inicio = pd.Timestamp(2026, 11, dia, 8, 0)
        for idx, pressao in enumerate(valores):
            linhas.append({
                "data": inicio + pd.Timedelta(minutes=10 * idx),
                "pressao": pressao,
            })
    return pd.DataFrame(linhas).sort_values("data").reset_index(drop=True)


class TesteFaixaOperacional(unittest.TestCase):
    def test_calcula_percentis_e_media_de_recuperacao_sem_referencia_de_zero(self):
        dados = historico_base()
        resultado = analisar_faixa_operacional(dados)
        self.assertEqual(resultado["status"], "Calculado")
        self.assertGreater(resultado["minimo"], 5.0)
        self.assertAlmostEqual(resultado["media"], dados["pressao"].mean())
        self.assertLess(resultado["maximo"], 19.0)
        self.assertEqual(resultado["episodios_detectados"], 3)
        self.assertEqual(resultado["episodios_recuperados"], 3)
        self.assertIsNone(resultado["media_criticidade_mca"])
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 3)
        self.assertEqual(resultado["episodios_excluidos_criticidade"], 0)
        self.assertEqual(resultado["tempos_recuperacao"], [30.0, 30.0, 30.0])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 30.0)

    def test_media_de_criticidade_usa_ultima_pressao_antes_de_cada_episodio_zero(self):
        resultado = analisar_faixa_operacional(historico_com_criticidade())
        self.assertEqual(resultado["episodios_zero_detectados"], 3)
        self.assertEqual(resultado["episodios_zero_com_referencia"], 3)
        self.assertEqual(resultado["pressao_anterior_zero_valores"], [4.0, 5.0, 9.0])
        self.assertAlmostEqual(resultado["media_criticidade_mca"], 6.0)

    def test_quedas_iguais_ou_inferiores_a_media_criticidade_sao_excluidas(self):
        resultado = analisar_faixa_operacional(historico_com_criticidade())
        episodios = resultado["episodios"]
        # Três episódios com zero, mais os pontos mínimos 6 e 5 mca, são excluídos.
        self.assertEqual(resultado["episodios_recuperados"], 8)
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 3)
        self.assertEqual(resultado["episodios_excluidos_criticidade"], 5)
        self.assertEqual(
            [ep["menor_pressao"] for ep in episodios if ep["incluido_tempo_recuperacao"]],
            [7.0, 8.0, 9.0],
        )
        self.assertTrue(all(
            ep["menor_pressao"] > 6.0
            for ep in episodios if ep["incluido_tempo_recuperacao"]
        ))
        self.assertFalse(episodios[-2]["incluido_tempo_recuperacao"])
        self.assertFalse(episodios[-1]["incluido_tempo_recuperacao"])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 30.0)

    def test_leituras_zero_consecutivas_contam_como_um_unico_episodio(self):
        resultado = analisar_faixa_operacional(historico_com_criticidade())
        # Cada uma das três ocorrências tem duas leituras consecutivas em zero.
        self.assertEqual(resultado["episodios_zero_detectados"], 3)
        self.assertEqual(len(resultado["episodios_zero"]), 3)

    def test_zero_sem_antecedente_a_menos_de_trinta_minutos_nao_compoe_media(self):
        dados = historico_com_criticidade()
        extra = pd.DataFrame([
            {"data": pd.Timestamp("2026-11-16 07:00"), "pressao": 4.0},
            {"data": pd.Timestamp("2026-11-16 07:45"), "pressao": 0.0},
            {"data": pd.Timestamp("2026-11-16 07:55"), "pressao": 0.0},
            {"data": pd.Timestamp("2026-11-16 08:05"), "pressao": 35.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        ultimo = resultado["episodios_zero"][-1]
        self.assertEqual(resultado["episodios_zero_detectados"], 4)
        self.assertFalse(ultimo["referencia_valida"])
        self.assertIsNone(ultimo["pressao_anterior_mca"])
        self.assertEqual(
            ultimo["motivo"], "Leitura anterior separada por mais de 30 minutos."
        )
        self.assertAlmostEqual(resultado["media_criticidade_mca"], 6.0)

    def test_lacuna_superior_a_trinta_minutos_interrompe_episodio_de_baixa_pressao(self):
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
        self.assertEqual(
            resultado["episodios"][-1]["status"],
            "Inconclusivo — lacuna superior a 30 minutos",
        )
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
        self.assertEqual(
            resultado["episodios"][-1]["status"],
            "Sem retorno à média até o fim do histórico",
        )
        self.assertEqual(resultado["episodios_incompletos"], 1)

    def test_exige_25_medicoes_em_cinco_dias(self):
        resultado = analisar_faixa_operacional(historico_base().iloc[:12])
        self.assertEqual(resultado["status"], "Dados insuficientes")
        self.assertIsNone(resultado["minimo"])
        self.assertIsNone(resultado["media"])
        self.assertIsNone(resultado["media_criticidade_mca"])
        self.assertIsNone(resultado["tempo_medio_recuperacao_min"])

    def test_exige_tres_episodios_elegiveis_para_resumo_temporal(self):
        dados = historico_base()
        dados = dados.loc[
            (dados["data"].dt.day <= 5) | (dados["data"].dt.day == 6)
        ]
        resultado = analisar_faixa_operacional(dados)
        self.assertEqual(resultado["episodios_recuperados"], 1)
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 1)
        self.assertIsNone(resultado["tempo_medio_recuperacao_min"])
        self.assertEqual(resultado["episodios_detectados"], 1)


if __name__ == "__main__":
    unittest.main()
