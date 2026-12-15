"""Faixa operacional e diagnóstico de trajetórias que terminam em perda total."""
from __future__ import annotations

import math

import pandas as pd

MIN_MEDICOES = 25
MIN_DIAS = 5
LACUNA_MAXIMA_MIN = 30
MIN_EPISODIOS_RECUPERADOS = 3
PRESSAO_PERDA_TOTAL_MCA = 0.0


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
        "episodios_perda_total": 0,
        "episodios_perda_total_com_trajetoria": 0,
        "episodios_perda_total_sem_trajetoria": 0,
        "episodios_incluidos_tempo_recuperacao": 0,
        "episodios_excluidos_criticidade": 0,
        "episodios_progressao_inconclusiva": 0,
        "tempos_recuperacao": [],
        "tempo_medio_recuperacao_min": None,
        "tempo_mediano_recuperacao_min": None,
        "tempo_p90_recuperacao_min": None,
        "tempo_maximo_recuperacao_min": None,
        "minimo_episodios_media": MIN_EPISODIOS_RECUPERADOS,
        "pressao_perda_total_mca": PRESSAO_PERDA_TOTAL_MCA,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
    }


def _fechar_episodio(
    inicio,
    menor_pressao,
    minimo,
    fim_observado,
    status,
    recuperacao=None,
    trajetoria_pressao=None,
    trajetoria_datas=None,
):
    tempo_observado = max(
        0.0, (fim_observado - inicio).total_seconds() / 60
    )
    tempo_recuperacao = (
        max(0.0, (recuperacao - inicio).total_seconds() / 60)
        if recuperacao is not None else None
    )
    pressao_trajetoria = list(trajetoria_pressao or [])
    datas_trajetoria = list(trajetoria_datas or [])
    perda_total = any(
        pressao == PRESSAO_PERDA_TOTAL_MCA for pressao in pressao_trajetoria
    )
    media_trajetoria = None
    medicoes_trajetoria = 0
    data_perda_total = None

    if perda_total:
        indice_zero = pressao_trajetoria.index(PRESSAO_PERDA_TOTAL_MCA)
        valores_ate_zero = pressao_trajetoria[:indice_zero + 1]
        medicoes_anteriores = [
            valor for valor in valores_ate_zero[:-1] if valor > 0
        ]
        data_perda_total = datas_trajetoria[indice_zero]
        medicoes_trajetoria = len(valores_ate_zero)
        # Sem ao menos uma leitura positiva anterior, não existe trajetória
        # observável para calcular a média; o episódio zero continua registrado.
        if medicoes_anteriores:
            media_trajetoria = float(pd.Series(valores_ate_zero).mean())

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
        "perda_total": bool(perda_total),
        "data_perda_total": data_perda_total,
        "pressao_media_trajetoria_perda_total_mca": media_trajetoria,
        "medicoes_trajetoria_ate_zero": int(medicoes_trajetoria),
        "status": status,
    }


def _classificar_progressao(episodios):
    """Classifica perda total somente quando há leitura exatamente igual a 0,00."""
    for episodio in episodios:
        perda_total = episodio["perda_total"]
        recuperou = episodio["tempo_recuperacao_min"] is not None

        if perda_total:
            episodio["desfecho_progressao"] = (
                "Perda total — atingiu exatamente 0,00 mca"
            )
        elif recuperou:
            episodio["desfecho_progressao"] = (
                "Recuperou antes de atingir 0,00 mca"
            )
        else:
            episodio["desfecho_progressao"] = (
                "Inconclusivo — não recuperou nem atingiu 0,00 mca"
            )

        episodio["desfecho_progressao_conhecido"] = bool(
            perda_total or recuperou
        )

    return episodios


def _analisar_patamares_progressao(episodios, pressao_minima_padrao):
    """Conta, por patamar inteiro, quantos episódios chegaram exatamente a zero.

    Um patamar é alcançado quando a menor leitura do episódio é igual ou
    inferior a ele. O percentual de perda total usa os desfechos conhecidos;
    episódios ainda sem recuperação e sem leitura zero ficam discriminados
    como inconclusivos.
    """
    if pressao_minima_padrao <= 0:
        return []

    limite_superior = max(1, int(math.ceil(pressao_minima_padrao)))
    tabela = []

    for patamar in range(limite_superior, 0, -1):
        atingiram = [
            ep for ep in episodios if ep["menor_pressao"] <= float(patamar)
        ]
        perda_total = [ep for ep in atingiram if ep["perda_total"]]
        recuperaram = [
            ep for ep in atingiram
            if ep["tempo_recuperacao_min"] is not None and not ep["perda_total"]
        ]
        inconclusivos = [
            ep for ep in atingiram if not ep["desfecho_progressao_conhecido"]
        ]
        desfechos_conhecidos = len(perda_total) + len(recuperaram)
        percentual = (
            float(100.0 * len(perda_total) / desfechos_conhecidos)
            if desfechos_conhecidos else None
        )
        tabela.append({
            "patamar_mca": float(patamar),
            "episodios_que_atingiram": len(atingiram),
            "episodios_com_desfecho_conhecido": desfechos_conhecidos,
            "episodios_com_perda_total": len(perda_total),
            "recuperaram_antes_de_zero": len(recuperaram),
            "episodios_inconclusivos": len(inconclusivos),
            "percentual_perda_total": percentual,
        })

    return tabela


def analisar_faixa_operacional(dados):
    """Calcula a faixa, a média das trajetórias que atingiram 0,00 e a recuperação.

    Cada episódio começa na primeira medição abaixo do P05. Sua trajetória
    termina na primeira leitura exatamente igual a 0,00 mca ou, se não houver
    zero, na recuperação da média padrão. A média de cada trajetória de perda
    total inclui todas as leituras desde o início do episódio até o primeiro
    zero, inclusive. A Pressão de Referência Crítica é a média aritmética das
    médias individuais dessas trajetórias, dando o mesmo peso a cada episódio.

    Quando o P05 é 0,00 mca, a referência crítica não se aplica. Quando não
    há trajetórias observáveis que antecedam uma leitura zero, a referência
    também fica indisponível. Se houver referência, episódios recuperados cuja
    menor pressão seja igual ou inferior a ela não entram nos resumos temporais.

    Lacunas superiores a 30 minutos interrompem o episódio; nenhuma pressão
    é interpolada ou extrapolada. Uma leitura próxima de zero, como 0,1 ou
    0,5 mca, não é considerada perda total: somente 0,00 mca.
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
    trajetoria_pressao = []
    trajetoria_datas = []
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
                    trajetoria_pressao=trajetoria_pressao,
                    trajetoria_datas=trajetoria_datas,
                ))
                inicio = None
                menor_pressao = None
                trajetoria_pressao = []
                trajetoria_datas = []

        if inicio is None:
            if pressao < minimo:
                inicio = instante
                menor_pressao = pressao
                trajetoria_pressao = [pressao]
                trajetoria_datas = [instante]
        else:
            menor_pressao = min(menor_pressao, pressao)
            # Registrar somente até a primeira perda total; leituras posteriores
            # pertencem à etapa de recuperação, não à trajetória de queda.
            if PRESSAO_PERDA_TOTAL_MCA not in trajetoria_pressao:
                trajetoria_pressao.append(pressao)
                trajetoria_datas.append(instante)

            if pressao >= media_padrao:
                episodios.append(_fechar_episodio(
                    inicio, menor_pressao, minimo, instante,
                    "Recuperado até a média padrão",
                    recuperacao=instante,
                    trajetoria_pressao=trajetoria_pressao,
                    trajetoria_datas=trajetoria_datas,
                ))
                inicio = None
                menor_pressao = None
                trajetoria_pressao = []
                trajetoria_datas = []

        anterior = linha

    if inicio is not None:
        episodios.append(_fechar_episodio(
            inicio, menor_pressao, minimo, anterior.data,
            "Sem retorno à média até o fim do histórico",
            trajetoria_pressao=trajetoria_pressao,
            trajetoria_datas=trajetoria_datas,
        ))

    _classificar_progressao(episodios)

    trajetorias_validas = [
        float(ep["pressao_media_trajetoria_perda_total_mca"])
        for ep in episodios
        if ep["pressao_media_trajetoria_perda_total_mca"] is not None
    ]
    episodios_perda_total = sum(ep["perda_total"] for ep in episodios)
    episodios_perda_total_com_trajetoria = len(trajetorias_validas)
    episodios_perda_total_sem_trajetoria = (
        episodios_perda_total - episodios_perda_total_com_trajetoria
    )

    if minimo <= 0.0 or not trajetorias_validas:
        pressao_referencia_critica = None
    else:
        pressao_referencia_critica = float(pd.Series(trajetorias_validas).mean())

    tabela_progressao = _analisar_patamares_progressao(episodios, minimo)

    for episodio in episodios:
        recuperado = episodio["tempo_recuperacao_min"] is not None
        acima_referencia = (
            pressao_referencia_critica is None
            or episodio["menor_pressao"] > pressao_referencia_critica
        )
        episodio["acima_pressao_referencia_critica"] = (
            bool(acima_referencia)
            if pressao_referencia_critica is not None else None
        )
        episodio["incluido_tempo_recuperacao"] = bool(
            recuperado and acima_referencia
        )
        if (
            recuperado
            and pressao_referencia_critica is not None
            and not acima_referencia
        ):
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
        "pressao_referencia_critica_mca": pressao_referencia_critica,
        "episodios_perda_total": int(episodios_perda_total),
        "episodios_perda_total_com_trajetoria": int(
            episodios_perda_total_com_trajetoria
        ),
        "episodios_perda_total_sem_trajetoria": int(
            episodios_perda_total_sem_trajetoria
        ),
        "episodios_incluidos_tempo_recuperacao": len(recuperados_elegiveis),
        "episodios_excluidos_criticidade": int(episodios_excluidos_criticidade),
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
        "pressao_perda_total_mca": PRESSAO_PERDA_TOTAL_MCA,
        "lacuna_maxima_min": LACUNA_MAXIMA_MIN,
    }
