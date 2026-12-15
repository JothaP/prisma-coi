"""Testes da Análise de Faixa Operacional e progressão crítica de loggers."""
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


def historico_com_progressao():
    linhas = []
    for dia in range(1, 8):
        for idx in range(200):
            linhas.append({
                "data": pd.Timestamp(2026, 11, dia, 0, 0) + pd.Timedelta(minutes=5 * idx),
                "pressao": 20.0 + (idx % 20),
            })

    eventos = [
        (8, [18.0, 5.0, 1.0, 0.0, 18.0, 35.0]),
        (9, [18.0, 4.0, 0.8, 0.0, 18.0, 35.0]),
        (10, [18.0, 6.0, 0.5, 0.0, 18.0, 35.0]),
        (11, [18.0, 3.0, 0.0, 18.0, 35.0]),
        (12, [18.0, 7.0, 1.0, 0.0, 18.0, 35.0]),
        (13, [18.0, 8.0, 16.0, 35.0]),
        (14, [18.0, 9.0, 16.0, 35.0]),
        (15, [18.0, 10.0, 16.0, 35.0]),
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
    def test_calcula_faixa_e_recuperacao_sem_referencia_critica(self):
        dados = historico_base()
        resultado = analisar_faixa_operacional(dados)
        self.assertEqual(resultado["status"], "Calculado")
        self.assertGreater(resultado["minimo"], 5.0)
        self.assertAlmostEqual(resultado["media"], dados["pressao"].mean())
        self.assertLess(resultado["maximo"], 19.0)
        self.assertEqual(resultado["episodios_detectados"], 3)
        self.assertEqual(resultado["episodios_recuperados"], 3)
        self.assertIsNone(resultado["pressao_referencia_critica_mca"])
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 3)
        self.assertEqual(resultado["episodios_excluidos_criticidade"], 0)
        self.assertEqual(resultado["tempos_recuperacao"], [30.0, 30.0, 30.0])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 30.0)

    def test_identifica_maior_patamar_com_100_porcento_de_progressao_e_minimo_de_cinco(self):
        resultado = analisar_faixa_operacional(historico_com_progressao())
        self.assertEqual(resultado["pressao_referencia_critica_mca"], 7.0)
        self.assertEqual(resultado["taxa_progressao_referencia_pct"], 100.0)
        self.assertEqual(resultado["episodios_evidencia_referencia"], 5)

        por_patamar = {
            linha["patamar_mca"]: linha
            for linha in resultado["progressao_por_patamar"]
        }
        self.assertEqual(por_patamar[7.0]["episodios_que_atingiram"], 5)
        self.assertEqual(por_patamar[7.0]["progressões_ate_1_mca"], 5)
        self.assertEqual(por_patamar[7.0]["percentual_progressao_critica"], 100.0)
        self.assertEqual(por_patamar[8.0]["episodios_que_atingiram"], 6)
        self.assertAlmostEqual(
            por_patamar[8.0]["percentual_progressao_critica"], 100 * 5 / 6
        )

    def test_referencia_critica_filtra_tempos_de_recuperacao(self):
        resultado = analisar_faixa_operacional(historico_com_progressao())
        self.assertEqual(resultado["episodios_recuperados"], 8)
        self.assertEqual(resultado["episodios_incluidos_tempo_recuperacao"], 3)
        self.assertEqual(resultado["episodios_excluidos_criticidade"], 5)
        incluidos = [
            ep["menor_pressao"] for ep in resultado["episodios"]
            if ep["incluido_tempo_recuperacao"]
        ]
        self.assertEqual(incluidos, [8.0, 9.0, 10.0])
        self.assertAlmostEqual(resultado["tempo_medio_recuperacao_min"], 30.0)

    def test_um_porcento_de_progressao_nao_define_referencia_sem_cinco_episodios(self):
        dados = historico_com_progressao()
        # Retém somente quatro dias de eventos, mantendo a base normal.
        dados = dados.loc[
            (dados["data"].dt.day <= 7) | (dados["data"].dt.day.isin([8, 9, 10, 11]))
        ]
        resultado = analisar_faixa_operacional(dados)
        self.assertIsNone(resultado["pressao_referencia_critica_mca"])
        self.assertEqual(resultado["episodios_progressao_critica"], 4)

    def test_inconclusivo_que_atingiu_patamar_impede_100_porcento_consistente(self):
        dados = historico_com_progressao()
        dia = pd.Timestamp("2026-11-16 08:00")
        extra = pd.DataFrame([
            {"data": dia, "pressao": 18.0},
            {"data": dia + pd.Timedelta(minutes=10), "pressao": 5.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        linha_5 = next(
            linha for linha in resultado["progressao_por_patamar"]
            if linha["patamar_mca"] == 5.0
        )
        self.assertEqual(linha_5["episodios_inconclusivos"], 1)
        self.assertFalse(linha_5["padrao_critico_consistente"])
        self.assertLess(resultado["pressao_referencia_critica_mca"], 5.0)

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

    def test_episodio_sem_retorno_e_sem_progressao_critica_e_inconclusivo(self):
        dados = historico_base()
        inicio = pd.Timestamp("2026-11-09 08:00")
        extra = pd.DataFrame([
            {"data": inicio, "pressao": 4.0},
            {"data": inicio + pd.Timedelta(minutes=10), "pressao": 2.0},
        ])
        resultado = analisar_faixa_operacional(
            pd.concat([dados, extra], ignore_index=True)
        )
        episodio = resultado["episodios"][-1]
        self.assertEqual(
            episodio["desfecho_progressao"],
            "Inconclusivo — não recuperou nem atingiu 1 mca ou menos",
        )

    def test_leitura_em_um_mca_ou_menos_configura_progressao_critica(self):
        resultado = analisar_faixa_operacional(historico_com_progressao())
        criticos = [
            ep for ep in resultado["episodios"] if ep["progrediu_zona_critica"]
        ]
        self.assertEqual(len(criticos), 5)
        self.assertTrue(all(ep["menor_pressao"] <= 1.0 for ep in criticos))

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
