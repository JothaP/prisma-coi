"""Indicadores de pressão para o Módulo 2 do PRISMA-COI.

As funções recebem registros já filtrados na interface por data, município,
ponto/bairro e faixa de pressão. Não consultam nem modificam o banco.
"""
from __future__ import annotations

import math

import pandas as pd


def media_pressao_mca(registros: pd.DataFrame) -> float | None:
    """Média aritmética das medições válidas; inclui leituras de zero mca.

    Entradas sem valor numérico, infinitas ou negativas são desconsideradas.
    Nunca substitui uma medição ausente por zero.
    """
    if registros is None or registros.empty or "MCA" not in registros.columns:
        return None
    valores = pd.to_numeric(
        registros["MCA"].astype(str).str.strip().str.replace(",", ".", regex=False),
        errors="coerce",
    )
    valores = valores.loc[
        valores.notna() & valores.map(math.isfinite) & valores.ge(0)
    ]
    if valores.empty:
        return None
    return float(valores.mean())
