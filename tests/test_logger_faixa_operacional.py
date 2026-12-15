"""Testes da Análise de Faixa Operacional e trajetórias com perda total."""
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
    eventos = [
        (6, [5.0, 8.0, 13.0, 16.0]),
        (7, [6.0, 9.0, 14.0, 16.0]),
        (8, [4.0, 10.0, 13.0, 15.0]),
    ]
    for dia, valores in eventos:
        inicio = pd.Timestamp(2026, 11, dia, 8, 0)
        for idx, pressao in enumerate(valores):
            linhas.append({
                "data": inicio + pd.Timedelta(minutes=idx * 10),
                "pressao": pressao,
            })
    return pd.DataFrame(linhas).sort_values("data").reset_index(drop=True)


def historico_com_trajetorias_zero():
    linhas = []
    for dia in range(1, 8):
        for idx in range(200):
            linhas.append({
                "data": pd.Timestamp(2026, 11, dia, 0, 0) + pd.Timedelta(minutes=5 * idx),
                "pressao": 20.0 + (idx % 20),
            })

    eventos = [
        (8, [18.0, 12.0, 6.0, 0.0, 0.0, 18.0, 35.0]),
        (9, [18.0, 10.0, 4.0, 0.0, 18.0, 35.0]),
        (10, [18.0, 14.0, 8.0, 0.0, 18.0, 35.0]),
        (11, [18.0, 16.0, 12.0, 8.0, 4.0, 0.0, 18.0, 35.0]),
        (12, [18.0, 15.0, 9.0, 3.0, 0.0, 18.0, 35.0]),
        (13, [18.0, 17.0, 16.0, 18.0, 35.0]),
        (14, [18.0, 12.0, 10.0, 15.0, 35.0]),
        (15, [18.0, 14.0, 13.0, 18.0, 35.0]),
    ]
    for dia, valores in eventos:
        inicio = pd.Timestamp(2026, 11, dia, 8, 0)
        for idx, pressao in enumerate(valores):
            linhas.append({
                "data": inicio + pd.Timedelta(minutes=10 * idx),
                "pressao": pressao,
            })
    return pd.DataFrame(linhas).sort_values("data").reset_index(drop=True)


def historico_minimo_zero():
    linhas = []
    for dia in range(1, 6):
        inicio = pd.Timestamp(2026, 11, dia, 0, 0)
        for idx in range(20):
            pressao = 0.0 if idx < 4 else 20.0 + (idx % 10)
            linhas.append({
                "data": inicio + pd.Timedelta(minutes=5 * idx),
                "pressao": pressao,
            })
    return pd.DataFrame(linhas).sort_values("data").reset_index(drop=True)


class TesteFaixaOperacional(unittest.TestCase):
    def test_calcula_faixa_e_recuperacao_sem_perda_total(self):
        resultado = analisar_faixa_operacional(historico_base())
        self.assertEqual(resultado["status"], "Calculado")
        self.assertEqual(resultado["episodios_detectados"], 3)
        self.assertEqual(resultado["episodios_recuperados"], 3)
        self.assertIsNone(resultado["pressao_referencia_critica_mca"])
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 3)
        self.assertEqual(resultado["episodios_excluidos_criticidade"], 0)
        self.assertEqual(resultado["tempos_recuperacao"], [30.0, 30.0, 30.0])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 30.0)

    def test_referencia_e_media_das_medias_de_cada_trajetoria_ate_zero(self):
        resultado = analisar_faixa_operacional(historico_com_trajetorias_zero())
        episodios_zero = [
            ep for ep in resultado["episodios"] if ep["perda_total"]
        ]
        medias = [
            ep["pressao_media_trajetoria_perda_total_mca"]
            for ep in episodios_zero
        ]
        esperado = sum(medias) / len(medias)
        self.assertEqual(resultado["episodios_perda_total"], 5)
        self.assertEqual(resultado["episodios_perda_total_com_trajetoria"], 5)
        self.assertAlmostEqual(resultado["pressao_referencia_critica_mca"], esperado)
        self.assertAlmostEqual(resultado["pressao_referencia_critica_mca"], 9.1333333333)
        # As duas leituras consecutivas em zero do primeiro evento contam uma trajetória.
        self.assertEqual(resultado["episodios"][0]["medicoes_trajetoria_ate_zero"], 4)

    def test_referencia_filtra_recuperacoes_iguais_ou_abaixo_da_media_da_trajetoria(self):
        resultado = analisar_faixa_operacional(historico_com_trajetorias_zero())
        self.assertEqual(resultado["episodios_recuperados"], 8)
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 3)
        self.assertEqual(resultado["episodios_excluidos_criticidade"], 5)
        incluidos = [
            ep["menor_pressao"] for ep in resultado["episodios"]
            if ep["incluido_tempo_recuperacao"]
        ]
        self.assertEqual(sorted(incluidos), [10.0, 13.0, 16.0])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 40.0)

    def test_pressao_positiva_proxima_de_zero_nao_configura_perda_total(self):
        dados = historico_com_trajetorias_zero()
        inicio = pd.Timestamp("2026-11-16 08:00")
        extra = pd.DataFrame([
            {"data": inicio, "pressao": 18.0},
            {"data": inicio + pd.Timedelta(minutes=10), "pressao": 5.0},
            {"data": inicio + pd.Timedelta(minutes=20), "pressao": 0.3},
            {"data": inicio + pd.Timedelta(minutes=30), "pressao": 18.0},
            {"data": inicio + pd.Timedelta(minutes=40), "pressao": 35.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        ultimo = resultado["episodios"][-1]
        self.assertFalse(ultimo["perda_total"])
        self.assertEqual(
            ultimo["desfecho_progressao"],
            "Recuperou antes de atingir 0,00 mca",
        )
        self.assertEqual(resultado["episodios_perda_total"], 5)

    def test_p05_igual_a_zero_nao_aponta_pressao_de_referencia(self):
        resultado = analisar_faixa_operacional(historico_minimo_zero())
        self.assertEqual(resultado["minimo"], 0.0)
        self.assertIsNone(resultado["pressao_referencia_critica_mca"])
        self.assertEqual(resultado["progressao_por_patamar"], [])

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
        self.assertEqual(
            resultado["episodios"][-1]["status"],
            "Inconclusivo — lacuna superior a 30 minutos",
        )

    def test_episodio_sem_retorno_e_sem_perda_total_e_inconclusivo(self):
        dados = historico_base()
        inicio = pd.Timestamp("2026-11-09 08:00")
        extra = pd.DataFrame([
            {"data": inicio, "pressao": 4.0},
            {"data": inicio + pd.Timedelta(minutes=10), "pressao": 2.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        self.assertEqual(
            resultado["episodios"][-1]["desfecho_progressao"],
            "Inconclusivo — não recuperou nem atingiu 0,00 mca",
        )

    def test_zeros_consecutivos_contam_como_uma_unica_perda_total(self):
        resultado = analisar_faixa_operacional(historico_com_trajetorias_zero())
        self.assertEqual(resultado["episodios_perda_total"], 5)
        self.assertEqual(
            sum(ep["perda_total"] for ep in resultado["episodios"]), 5
        )

    def test_perda_total_sem_pressao_positiva_anterior_nao_compoe_media(self):
        dados = historico_com_trajetorias_zero()
        inicio = pd.Timestamp("2026-11-16 08:00")
        extra = pd.DataFrame([
            {"data": inicio, "pressao": 0.0},
            {"data": inicio + pd.Timedelta(minutes=10), "pressao": 0.0},
            {"data": inicio + pd.Timedelta(minutes=20), "pressao": 18.0},
            {"data": inicio + pd.Timedelta(minutes=30), "pressao": 35.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        self.assertEqual(resultado["episodios_perda_total"], 6)
        self.assertEqual(resultado["episodios_perda_total_sem_trajetoria"], 1)
        self.assertAlmostEqual(resultado["pressao_referencia_critica_mca"], 9.1333333333)

    def test_exige_25_medicoes_em_cinco_dias(self):
        resultado = analisar_faixa_operacional(historico_base().iloc[:12])
        self.assertEqual(resultado["status"], "Dados insuficientes")
        self.assertIsNone(resultado["minimo"])
        self.assertIsNone(resultado["pressao_referencia_critica_mca"])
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


if __name__ == "__main__":
    unittest.main()
