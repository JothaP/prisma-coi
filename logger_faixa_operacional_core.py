"""Faixa operacional individual e tempo de recuperação de loggers."""
from __future__ import annotations

import pandas as pd

MIN_MEDICOES = 25
MIN_DIAS = 5
LACUNA_MAXIMA_MIN = 30
MIN_EPISODIOS_RECUPERADOS = 3


def analisar_faixa_operacional(dados):
    """Calcula P05/P95 do histórico completo e recuperação após queda abaixo do P05.

    Episódios só são contínuos quando não há lacuna superior a 30 minutos.
    Apenas episódios que retornam ao P05 são considerados recuperados.
    A média só é apresentada com pelo menos três recuperações observadas.
    """
    if dados is None or dados.empty:
        raise ValueError("O histórico não contém medições.")
    if not {"data", "pressao"}.issubset(dados.columns):
        raise ValueError("O histórico precisa conter as colunas data e pressao.")

    serie = dados[["data", "pressao"]].copy()
    serie["data"] = pd.to_datetime(serie["data"], errors="coerce")
    serie["pressao"] = pd.to_numeric(serie["pressao"], errors="coerce")
    serie = (
        serie.replace([float("inf"), float("-inf")], pd.NA)
        .dropna(subset=["data", "pressao"])
        .sort_values("data")
        .drop_duplicates("data", keep="last")
        .reset_index(drop=True)
    )
    if serie.empty:
        raise ValueError("Não há medições válidas de data e pressão.")

    dias = int(serie["data"].dt.date.nunique())
    quantidade = int(len(serie))
    if quantidade < MIN_MEDICOES or dias < MIN_DIAS:
        return {
            "status": "Dados insuficientes",
            "quantidade": quantidade,
            "dias": dias,
            "minimo": None,
            "media": None,
            "maximo": None,
            "episodios_detectados": 0,
            "episodios_recuperados": 0,
            "episodios_incompletos": 0,
            "tempos_recuperacao": [],
            "tempo_medio_recuperacao_min": None,
            "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
            "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
        }

    minimo = float(serie["pressao"].quantile(0.05))
    media_padrao = float(serie["pressao"].mean())
    maximo = float(serie["pressao"].quantile(0.95))
    tempos = []
    detectados = 0
    incompletos = 0
    inicio = None
    anterior = None

    for linha in serie.itertuples(index=False):
        instante = linha.data
        pressao = float(linha.pressao)
        if anterior is not None:
            lacuna = (instante - anterior.data).total_seconds() / 60
            if lacuna > LACUNA_MAXIMA_MIN and inicio is not None:
                incompletos += 1
                inicio = None

        if inicio is None:
            if pressao < minimo:
                inicio = instante
                detectados += 1
        elif pressao >= minimo:
            duracao = (instante - inicio).total_seconds() / 60
            if duracao >= 0:
                tempos.append(float(duracao))
            inicio = None

        anterior = linha

    if inicio is not None:
        incompletos += 1

    media = (
        float(sum(tempos) / len(tempos))
        if len(tempos) >= MIN_EPISODIOS_RECUPERADOS else None
    )
    return {
        "status": "Calculado",
        "quantidade": quantidade,
        "dias": dias,
        "minimo": minimo,
        "media": media_padrao,
        "maximo": maximo,
        "episodios_detectados": detectados,
        "episodios_recuperados": len(tempos),
        "episodios_incompletos": incompletos,
        "tempos_recuperacao": tempos,
        "tempo_medio_recuperacao_min": media,
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
    }
