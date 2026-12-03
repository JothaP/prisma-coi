"""Faixas de pressão do Módulo 2, alinhadas ao monitoramento do Módulo 1.

Intervalos exclusivos: 0, (0,5], (5,10), [10,15], (15,+inf).
Leituras decimais de 9 a 10 mca também são classificadas.
"""
from __future__ import annotations

import math

import pandas as pd


COR_SEM_PRESSAO = "#FF5C60"
COR_BAIXA_PRESSAO = "#F8DC00"
COR_EM_ATENCAO = "#FF8FE1"
COR_NORMAL = "#2563EB"
COR_ALTA_PRESSAO = "#22C55E"

FAIXAS_MCA = (
    "Todas",
    "Sem Pressão (0 MCA)",
    "Baixa Pressão (> 0 e ≤ 5 MCA)",
    "Em Atenção (> 5 e < 10 MCA)",
    "Normal (≥ 10 e ≤ 15 MCA)",
    "Alta Pressão (> 15 MCA)",
)


def mp_classificar_pressao(pressao):
    """Devolve categoria e cor de uma medição de pressão válida."""
    valor = float(pressao)
    if not math.isfinite(valor) or valor < 0:
        raise ValueError("Medição de pressão inválida.")
    if valor == 0:
        return "Sem Pressão", COR_SEM_PRESSAO
    if valor <= 5:
        return "Baixa Pressão", COR_BAIXA_PRESSAO
    if valor < 10:
        return "Em Atenção", COR_EM_ATENCAO
    if valor <= 15:
        return "Normal", COR_NORMAL
    return "Alta Pressão", COR_ALTA_PRESSAO


def mp_prioridade_pressao(pressao):
    """Ordem de prioridade dos marcadores: pior pressão tem maior valor."""
    valor = float(pressao)
    if not math.isfinite(valor) or valor < 0:
        raise ValueError("Medição de pressão inválida.")
    if valor == 0:
        return 5
    if valor <= 5:
        return 4
    if valor < 10:
        return 3
    if valor <= 15:
        return 2
    return 1


def mp_mascaras_pressao(valores):
    """Máscaras mutuamente exclusivas com os mesmos limites dos marcadores."""
    serie = pd.to_numeric(valores, errors="coerce")
    serie = serie.where(serie.map(math.isfinite))
    return {
        FAIXAS_MCA[1]: serie.eq(0),
        FAIXAS_MCA[2]: serie.gt(0) & serie.le(5),
        FAIXAS_MCA[3]: serie.gt(5) & serie.lt(10),
        FAIXAS_MCA[4]: serie.ge(10) & serie.le(15),
        FAIXAS_MCA[5]: serie.gt(15),
    }


def mp_filtrar_faixa(df, faixa):
    """Filtra as linhas sem alterar o DataFrame de origem."""
    if faixa == "Todas":
        return df
    if faixa not in FAIXAS_MCA:
        raise ValueError("Faixa de pressão desconhecida.")
    mascaras = mp_mascaras_pressao(df["MCA"])
    return df.loc[mascaras[faixa]].copy()


def mp_filtrar_selecao(df_periodo, municipio, ponto, faixa):
    """Aplica município, ponto e MCA à base já filtrada pelo período.

    O resultado é a única fonte para mapa, indicadores, edição e exportações
    XLSX/KML. Nunca amplia a seleção para o histórico completo.
    """
    filtrado = df_periodo
    if municipio != "Todos":
        filtrado = filtrado.loc[filtrado["Município"] == municipio]
    if ponto != "Todos":
        filtrado = filtrado.loc[filtrado["Pontos"] == ponto]
    return mp_filtrar_faixa(filtrado, faixa).copy()


def mp_contar_faixas(df):
    """Contagem dos registros de cada faixa, sobre os filtros já aplicados."""
    if df is None or df.empty:
        return {faixa: 0 for faixa in FAIXAS_MCA[1:]}
    return {
        faixa: int(mascara.sum())
        for faixa, mascara in mp_mascaras_pressao(df["MCA"]).items()
    }
