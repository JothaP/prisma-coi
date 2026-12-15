"""Faixa operacional individual e diagnóstico descritivo de recuperação de loggers."""
from __future__ import annotations

import pandas as pd

MIN_MEDICOES = 25
MIN_DIAS = 5
LACUNA_MAXIMA_MIN = 30
MIN_EPISODIOS_RECUPERADOS = 3
LIMIAR_ZERO_MCA = 0.5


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
        "episodios_zero": [],
        "episodios_zero_detectados": 0,
        "episodios_zero_com_referencia": 0,
        "pressao_anterior_zero_valores": [],
        "media_criticidade_mca": None,
        "tem_referencia_criticidade": False,
        "episodios_incluidos_tempo_recuperacao": 0,
        "episodios_excluidos_criticidade": 0,
        "tempos_recuperacao": [],
        "tempo_medio_recuperacao_min": None,
        "tempo_mediano_recuperacao_min": None,
        "tempo_p90_recuperacao_min": None,
        "tempo_maximo_recuperacao_min": None,
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
        "limiar_zero_mca": LIMIAR_ZERO_MCA,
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


def _detectar_episodios_zero(serie):
    """Agrupa leituras consecutivas próximas de zero e captura o ponto anterior.

    Uma ocorrência é iniciada na transição de pressão acima de 0,5 mca para
    pressão <= 0,5 mca. O antecedente só é válido quando é positivo acima
    desse limiar e foi medido até 30 minutos antes do início da ocorrência.
    """
    eventos = []
    anterior = None

    for linha in serie.itertuples(index=False):
        instante = linha.data
        pressao = float(linha.pressao)
        proximo_de_zero = pressao <= LIMIAR_ZERO_MCA

        if proximo_de_zero and (
            anterior is None or float(anterior.pressao) > LIMIAR_ZERO_MCA
        ):
            evento = {
                "inicio_zero": instante,
                "pressao_anterior_mca": None,
                "data_pressao_anterior": None,
                "intervalo_anterior_min": None,
                "referencia_valida": False,
                "motivo": "",
            }

            if anterior is None:
                evento["motivo"] = "Não há leitura anterior no histórico."
            else:
                intervalo = (instante - anterior.data).total_seconds() / 60
                evento["intervalo_anterior_min"] = float(intervalo)
                if intervalo > LACUNA_MAXIMA_MIN:
                    evento["motivo"] = (
                        "Leitura anterior separada por mais de 30 minutos."
                    )
                elif float(anterior.pressao) <= LIMIAR_ZERO_MCA:
                    evento["motivo"] = (
                        "A leitura anterior já estava próxima de zero."
                    )
                else:
                    evento["pressao_anterior_mca"] = float(anterior.pressao)
                    evento["data_pressao_anterior"] = anterior.data
                    evento["referencia_valida"] = True
                    evento["motivo"] = "Pressão anterior válida."

            eventos.append(evento)

        anterior = linha

    return eventos


def analisar_faixa_operacional(dados):
    """Calcula faixa, média de criticidade e recuperação até a média padrão.

    A média de criticidade é a média das últimas pressões positivas válidas
    antes de cada episódio em que o logger chega a <=0,5 mca. Um antecedente
    precisa estar a no máximo 30 minutos do início da ocorrência.

    Se houver referência de criticidade, episódios cuja menor pressão seja
    igual ou inferior a essa média não entram no resumo dos tempos de
    recuperação. Sem referência, os tempos recuperados são mantidos sem
    filtragem, com a ausência de referência informada à interface.

    Lacunas superiores a 30 minutos interrompem episódios de baixa pressão;
    nenhuma pressão é interpolada ou extrapolada.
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

    episodios_zero = _detectar_episodios_zero(serie)
    pressoes_anteriores_zero = [
        float(evento["pressao_anterior_mca"])
        for evento in episodios_zero if evento["referencia_valida"]
    ]
    media_criticidade = (
        float(pd.Series(pressoes_anteriores_zero).mean())
        if pressoes_anteriores_zero else None
    )
    tem_referencia_criticidade = media_criticidade is not None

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

    for episodio in episodios:
        recuperado = episodio["tempo_recuperacao_min"] is not None
        if tem_referencia_criticidade:
            acima_criticidade = (
                episodio["menor_pressao"] > media_criticidade
            )
            episodio["acima_media_criticidade"] = bool(acima_criticidade)
            episodio["criterio_criticidade"] = (
                "Acima da média de criticidade"
                if acima_criticidade
                else "Crítico — menor pressão igual ou inferior à média"
            )
        else:
            acima_criticidade = True
            episodio["acima_media_criticidade"] = None
            episodio["criterio_criticidade"] = (
                "Sem referência de criticidade — mantido sem filtro"
            )

        episodio["incluido_tempo_recuperacao"] = bool(
            recuperado and acima_criticidade
        )
        if recuperado and tem_referencia_criticidade and not acima_criticidade:
            episodio["status"] = (
                "Recuperado até a média padrão — excluído do tempo médio "
                "por criticidade"
            )

    recuperados = [
        episodio for episodio in episodios
        if episodio["tempo_recuperacao_min"] is not None
    ]
    recuperados_elegiveis = [
        episodio for episodio in episodios
        if episodio["incluido_tempo_recuperacao"]
    ]
    tempos = [
        float(episodio["tempo_recuperacao_min"])
        for episodio in recuperados_elegiveis
    ]
    amostra_suficiente = len(tempos) >= MIN_EPISODIOS_RECUPERADOS
    episodios_excluidos_criticidade = sum(
        recuperado["tempo_recuperacao_min"] is not None
        and not recuperado["incluido_tempo_recuperacao"]
        for recuperado in episodios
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
        "episodios_zero": episodios_zero,
        "episodios_zero_detectados": len(episodios_zero),
        "episodios_zero_com_referencia": len(pressoes_anteriores_zero),
        "pressao_anterior_zero_valores": pressoes_anteriores_zero,
        "media_criticidade_mca": media_criticidade,
        "tem_referencia_criticidade": tem_referencia_criticidade,
        "episodios_incluidos_tempo_recuperacao": len(recuperados_elegiveis),
        "episodios_excluidos_criticidade": int(episodios_excluidos_criticidade),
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
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
        "limiar_zero_mca": LIMIAR_ZERO_MCA,
    }
