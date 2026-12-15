"""Faixa operacional e análise histórica de progressão para pressão crítica."""
from __future__ import annotations

import math

import pandas as pd

MIN_MEDICOES = 25
MIN_DIAS = 5
LACUNA_MAXIMA_MIN = 30
MIN_EPISODIOS_RECUPERADOS = 3
PRESSAO_PROGRESSAO_CRITICA_MCA = 1.0
MIN_EPISODIOS_EVIDENCIA_CRITICA = 5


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
        "progressao_por_patamar": [],
        "pressao_referencia_critica_mca": None,
        "taxa_progressao_referencia_pct": None,
        "episodios_evidencia_referencia": 0,
        "episodios_incluidos_tempo_recuperacao": 0,
        "episodios_excluidos_criticidade": 0,
        "episodios_progressao_critica": 0,
        "episodios_progressao_inconclusiva": 0,
        "tempos_recuperacao": [],
        "tempo_medio_recuperacao_min": None,
        "tempo_mediano_recuperacao_min": None,
        "tempo_p90_recuperacao_min": None,
        "tempo_maximo_recuperacao_min": None,
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "minimo_episodios_evidencia_critica": MIN_EPISODIOS_EVIDENCIA_CRITICA,
        "pressao_progressao_critica_mca": PRESSAO_PROGRESSAO_CRITICA_MCA,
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


def _classificar_progressao(episodios):
    """Classifica o desfecho observado de cada episódio de baixa pressão."""
    for episodio in episodios:
        progrediu = (
            episodio["menor_pressao"] <= PRESSAO_PROGRESSAO_CRITICA_MCA
        )
        recuperou = episodio["tempo_recuperacao_min"] is not None
        episodio["progrediu_zona_critica"] = bool(progrediu)

        if progrediu:
            episodio["desfecho_progressao"] = (
                "Progressão crítica — atingiu 1 mca ou menos antes de recuperar"
            )
        elif recuperou:
            episodio["desfecho_progressao"] = (
                "Recuperou sem atingir 1 mca ou menos"
            )
        else:
            episodio["desfecho_progressao"] = (
                "Inconclusivo — não recuperou nem atingiu 1 mca ou menos"
            )

        episodio["desfecho_progressao_conhecido"] = bool(progrediu or recuperou)

    return episodios


def _analisar_patamares_progressao(episodios, pressao_minima_padrao):
    """Mede a proporção de episódios que progridem até <=1 mca por patamar.

    Um patamar inteiro é alcançado quando a menor leitura do episódio é igual
    ou inferior a ele. Episódios cujo desfecho ainda é desconhecido são
    informados à parte e impedem que o patamar seja considerado referência
    crítica consistente.
    """
    limite_superior = max(1, int(math.ceil(pressao_minima_padrao)))
    tabela = []

    for patamar in range(limite_superior, 0, -1):
        atingiram = [
            ep for ep in episodios if ep["menor_pressao"] <= float(patamar)
        ]
        criticos = [
            ep for ep in atingiram if ep["progrediu_zona_critica"]
        ]
        recuperados_sem_progressao = [
            ep for ep in atingiram
            if (
                ep["tempo_recuperacao_min"] is not None
                and not ep["progrediu_zona_critica"]
            )
        ]
        inconclusivos = [
            ep for ep in atingiram
            if not ep["desfecho_progressao_conhecido"]
        ]
        avaliaveis = len(criticos) + len(recuperados_sem_progressao)
        percentual = (
            float(100.0 * len(criticos) / avaliaveis)
            if avaliaveis else None
        )
        tabela.append({
            "patamar_mca": float(patamar),
            "episodios_que_atingiram": len(atingiram),
            "episodios_com_desfecho_conhecido": avaliaveis,
            "progressões_ate_1_mca": len(criticos),
            "recuperaram_sem_atingir_1_mca": len(recuperados_sem_progressao),
            "episodios_inconclusivos": len(inconclusivos),
            "percentual_progressao_critica": percentual,
            "evidencia_suficiente": bool(
                len(atingiram) >= MIN_EPISODIOS_EVIDENCIA_CRITICA
            ),
            "padrao_critico_consistente": bool(
                len(atingiram) >= MIN_EPISODIOS_EVIDENCIA_CRITICA
                and len(inconclusivos) == 0
                and len(criticos) == len(atingiram)
            ),
        })

    candidatos = [
        linha["patamar_mca"]
        for linha in tabela if linha["padrao_critico_consistente"]
    ]
    referencia = max(candidatos) if candidatos else None
    linha_referencia = next(
        (linha for linha in tabela if linha["patamar_mca"] == referencia),
        None,
    )

    return tabela, referencia, linha_referencia


def analisar_faixa_operacional(dados):
    """Calcula P05/P95, recuperação até a média e progressão para <=1 mca.

    Os episódios começam na primeira medição abaixo do P05 e terminam na
    primeira medição que alcança a média padrão. Uma progressão crítica é
    registrada se o episódio atingir 1 mca ou menos antes dessa recuperação.

    A pressão de referência crítica é o maior patamar inteiro, entre 1 mca
    e o teto do P05, no qual pelo menos cinco episódios chegaram ao patamar,
    todos tiveram desfecho conhecido e todos progrediram até 1 mca ou menos.
    Episódios sem recuperação e sem progressão crítica são inconclusivos:
    entram na contagem de episódios que atingiram o patamar, mas impedem
    classificá-lo como referência crítica consistente.

    Se houver referência, episódios recuperados cuja menor pressão seja
    igual ou inferior a ela ficam fora dos resumos temporais. Sem referência
    consistente, os tempos dos episódios recuperados são mantidos sem filtro.

    Lacunas superiores a 30 minutos interrompem o episódio; nenhuma pressão
    é interpolada ou extrapolada.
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

    _classificar_progressao(episodios)
    tabela_progressao, referencia_critica, linha_referencia = (
        _analisar_patamares_progressao(episodios, minimo)
    )

    for episodio in episodios:
        recuperado = episodio["tempo_recuperacao_min"] is not None
        acima_referencia = (
            referencia_critica is None
            or episodio["menor_pressao"] > referencia_critica
        )
        episodio["acima_pressao_referencia_critica"] = (
            bool(acima_referencia) if referencia_critica is not None else None
        )
        episodio["incluido_tempo_recuperacao"] = bool(
            recuperado and acima_referencia
        )
        if recuperado and referencia_critica is not None and not acima_referencia:
            episodio["status"] = (
                "Recuperado até a média padrão — excluído do tempo médio "
                "por atingir a pressão de referência crítica"
            )

    recuperados = [
        ep for ep in episodios if ep["tempo_recuperacao_min"] is not None
    ]
    recuperados_elegiveis = [
        ep for ep in episodios if ep["incluido_tempo_recuperacao"]
    ]
    tempos = [
        float(ep["tempo_recuperacao_min"])
        for ep in recuperados_elegiveis
    ]
    amostra_suficiente = len(tempos) >= MIN_EPISODIOS_RECUPERADOS
    episodios_excluidos_criticidade = sum(
        ep["tempo_recuperacao_min"] is not None
        and not ep["incluido_tempo_recuperacao"]
        for ep in episodios
    )
    episodios_progressao_critica = sum(
        ep["progrediu_zona_critica"] for ep in episodios
    )
    episodios_progressao_inconclusiva = sum(
        not ep["desfecho_progressao_conhecido"] for ep in episodios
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
        "progressao_por_patamar": tabela_progressao,
        "pressao_referencia_critica_mca": referencia_critica,
        "taxa_progressao_referencia_pct": (
            float(linha_referencia["percentual_progressao_critica"])
            if linha_referencia is not None else None
        ),
        "episodios_evidencia_referencia": (
            int(linha_referencia["episodios_que_atingiram"])
            if linha_referencia is not None else 0
        ),
        "episodios_incluidos_tempo_recuperacao": len(recuperados_elegiveis),
        "episodios_excluidos_criticidade": int(episodios_excluidos_criticidade),
        "episodios_progressao_critica": int(episodios_progressao_critica),
        "episodios_progressao_inconclusiva": int(episodios_progressao_inconclusiva),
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
        "minimo_episodios_evidencia_critica": MIN_EPISODIOS_EVIDENCIA_CRITICA,
        "pressao_progressao_critica_mca": PRESSAO_PROGRESSAO_CRITICA_MCA,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
    }
