"""Faixa operacional individual e diagnóstico descritivo de recuperação de loggers."""
from __future__ import annotations

import pandas as pd

MIN_MEDICOES = 25
MIN_DIAS = 5
LACUNA_MAXIMA_MIN = 30
MIN_EPISODIOS_RECUPERADOS = 3


def _resultado_insuficiente(quantidade, dias):
    return {
        "status": "Dados insuficientes",
        "quantidade": quantidade,
        "dias": dias,
        "minimo": None,
        "media": None,
        "maximo": None,
        "menor_pressao_observada": None,
        "medicoes_abaixo_minimo": 0,
        "percentual_medicoes_abaixo_minimo": None,
        "episodios_detectados": 0,
        "episodios_recuperados": 0,
        "episodios_incompletos": 0,
        "episodios": [],
        "tempos_recuperacao": [],
        "tempo_medio_recuperacao_min": None,
        "tempo_mediano_recuperacao_min": None,
        "tempo_p90_recuperacao_min": None,
        "tempo_maximo_recuperacao_min": None,
        "profundidade_media_quedas_mca": None,
        "reducao_maxima_considerada_mca": None,
        "pressao_minima_elegivel_recuperacao_mca": None,
        "episodios_incluidos_tempo_recuperacao": 0,
        "episodios_excluidos_queda_intensa": 0,
        "tolerancia_reducao_percentual": 15.0,
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
    }


def _fechar_episodio(inicio, menor_pressao, minimo, fim_observado, status, recuperacao=None):
    tempo_observado = max(
        0.0, (fim_observado - inicio).total_seconds() / 60
    )
    tempo_recuperacao = (
        max(0.0, (recuperacao - inicio).total_seconds() / 60)
        if recuperacao is not None else None
    )
    return {
        "inicio": inicio,
        "menor_pressao": float(menor_pressao),
        "reducao_abaixo_minimo": float(max(0.0, minimo - menor_pressao)),
        "fim_observado": fim_observado,
        "recuperacao": recuperacao,
        "tempo_observado_min": float(tempo_observado),
        "tempo_recuperacao_min": (
            float(tempo_recuperacao) if tempo_recuperacao is not None else None
        ),
        "status": status,
    }


def analisar_faixa_operacional(dados):
    """Calcula P05/P95, média operacional e recuperações até a média.

    Um episódio começa na primeira medição abaixo do P05 e só é considerado
    recuperado na primeira medição igual ou superior à média do histórico.
    Lacunas superiores a 30 minutos interrompem a observação e tornam o
    episódio inconclusivo; nenhuma pressão é interpolada ou extrapolada.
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
        return _resultado_insuficiente(quantidade, dias)

    minimo = float(serie["pressao"].quantile(0.05))
    media_padrao = float(serie["pressao"].mean())
    maximo = float(serie["pressao"].quantile(0.95))
    menor_pressao_observada = float(serie["pressao"].min())
    abaixo = serie["pressao"] < minimo
    medicoes_abaixo = int(abaixo.sum())
    percentual_abaixo = float(100.0 * medicoes_abaixo / quantidade)

    episodios = []
    inicio = None
    menor_pressao = None
    anterior = None

    for linha in serie.itertuples(index=False):
        instante = linha.data
        pressao = float(linha.pressao)

        if anterior is not None and inicio is not None:
            lacuna = (instante - anterior.data).total_seconds() / 60
            if lacuna > LACUNA_MAXIMA_MIN:
                episodios.append(_fechar_episodio(
                    inicio, menor_pressao, minimo, anterior.data,
                    "Inconclusivo — lacuna superior a 30 minutos",
                ))
                inicio = None
                menor_pressao = None

        if inicio is None:
            if pressao < minimo:
                inicio = instante
                menor_pressao = pressao
        else:
            menor_pressao = min(menor_pressao, pressao)
            if pressao >= media_padrao:
                episodios.append(_fechar_episodio(
                    inicio, menor_pressao, minimo, instante,
                    "Recuperado até a média padrão",
                    recuperacao=instante,
                ))
                inicio = None
                menor_pressao = None

        anterior = linha

    if inicio is not None:
        episodios.append(_fechar_episodio(
            inicio, menor_pressao, minimo, anterior.data,
            "Sem retorno à média até o fim do histórico",
        ))

    # A redução média é calculada sobre a profundidade observada de todos
    # os episódios. A tolerância de 15% define quais quedas podem compor
    # a referência temporal; episódios mais profundos continuam no histórico.
    profundidades = [ep["reducao_abaixo_minimo"] for ep in episodios]
    profundidade_media = (
        float(pd.Series(profundidades).mean()) if profundidades else None
    )
    reducao_maxima_considerada = (
        float(profundidade_media * 1.15)
        if profundidade_media is not None else None
    )
    pressao_minima_elegivel = (
        float(minimo - reducao_maxima_considerada)
        if reducao_maxima_considerada is not None else None
    )

    for episodio in episodios:
        dentro_tolerancia = (
            reducao_maxima_considerada is not None
            and episodio["reducao_abaixo_minimo"] <= reducao_maxima_considerada
        )
        recuperado = episodio["tempo_recuperacao_min"] is not None
        episodio["dentro_tolerancia_reducao"] = bool(dentro_tolerancia)
        episodio["incluido_tempo_recuperacao"] = bool(
            recuperado and dentro_tolerancia
        )
        if recuperado and not dentro_tolerancia:
            episodio["status"] = (
                "Recuperado até a média padrão — excluído do tempo médio "
                "por queda acima da tolerância"
            )

    recuperados = [
        ep for ep in episodios if ep["tempo_recuperacao_min"] is not None
    ]
    recuperados_elegiveis = [
        ep for ep in episodios if ep["incluido_tempo_recuperacao"]
    ]
    tempos = [
        float(ep["tempo_recuperacao_min"]) for ep in recuperados_elegiveis
    ]
    amostra_suficiente = len(tempos) >= MIN_EPISODIOS_RECUPERADOS
    episodios_excluidos_queda_intensa = sum(
        not ep["dentro_tolerancia_reducao"] for ep in episodios
    )

    return {
        "status": "Calculado",
        "quantidade": quantidade,
        "dias": dias,
        "minimo": minimo,
        "media": media_padrao,
        "maximo": maximo,
        "menor_pressao_observada": menor_pressao_observada,
        "medicoes_abaixo_minimo": medicoes_abaixo,
        "percentual_medicoes_abaixo_minimo": percentual_abaixo,
        "episodios_detectados": len(episodios),
        "episodios_recuperados": len(recuperados),
        "episodios_incompletos": len(episodios) - len(recuperados),
        "episodios": episodios,
        "tempos_recuperacao": tempos,
        "tempo_medio_recuperacao_min": (
            float(pd.Series(tempos).mean()) if amostra_suficiente else None
        ),
        "tempo_mediano_recuperacao_min": (
            float(pd.Series(tempos).median()) if amostra_suficiente else None
        ),
        "tempo_p90_recuperacao_min": (
            float(pd.Series(tempos).quantile(0.90)) if amostra_suficiente else None
        ),
        "tempo_maximo_recuperacao_min": (
            float(max(tempos)) if amostra_suficiente else None
        ),
        "profundidade_media_quedas_mca": profundidade_media,
        "reducao_maxima_considerada_mca": reducao_maxima_considerada,
        "pressao_minima_elegivel_recuperacao_mca": pressao_minima_elegivel,
        "episodios_incluidos_tempo_recuperacao": len(recuperados_elegiveis),
        "episodios_excluidos_queda_intensa": episodios_excluidos_queda_intensa,
        "tolerancia_reducao_percentual": 15.0,
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
    }
