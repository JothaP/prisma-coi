"""KPIs da planilha de serviços no Módulo 4.6 (sem usar a base de O.S.).

Os indicadores representam o acompanhamento original, inclusive linhas
repetidas: o lote de divergências pode consolidar duplicatas, mas os KPIs
não devem subcontar os registros existentes na planilha de serviços.
"""
from __future__ import annotations

from collections import Counter
import math
import re
import unicodedata

import pandas as pd


def _texto(valor):
    if valor is None or pd.isna(valor):
        return ""
    return re.sub(r"\s+", " ", str(valor)).strip()


def _chave_nome(valor):
    texto = unicodedata.normalize("NFKD", _texto(valor).casefold())
    return "".join(letra for letra in texto if not unicodedata.combining(letra))


def _numero_dias(valor):
    """Lê números de dias com ponto decimal ou convenção brasileira."""
    texto = _texto(valor).replace("\u2212", "-").replace(" ", "")
    if not texto or texto in {"-", "—"}:
        return None
    if not re.fullmatch(r"[+-]?(?:\d+([.,]\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?)", texto):
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        numero = float(texto)
    except ValueError:
        return None
    return numero if math.isfinite(numero) else None


def _prazo_excedido(linha):
    """Usa Dias restantes (negativo = atraso), sem recalcular pelo relógio."""
    restante = _numero_dias(linha.get("dias_restantes"))
    if restante is not None:
        return max(0.0, -restante)
    aberto = _numero_dias(linha.get("dias_em_aberto"))
    prazo = _numero_dias(linha.get("prazo_dias"))
    if aberto is None or prazo is None:
        return None
    return max(0.0, aberto - prazo)


def resumir_servicos(planilha: pd.DataFrame) -> dict:
    """Produz contagem geral, serviço mais frequente, atraso e códigos únicos.

    `servico` equivale à coluna 'Serviço' do arquivo de acompanhamento,
    não à coluna de texto livre 'Descrição'. `dias_restantes` equivale
    à coluna 'Dias restantes' (valor negativo indica vencimento).
    """
    if planilha is None:
        raise ValueError("Planilha de serviços não informada.")
    if not {"os", "servico", "codigo"}.issubset(planilha.columns):
        raise ValueError("Faltam colunas de O.S., Serviço ou Código.")

    contagem = Counter()
    rotulos = {}
    codigos = set()
    maior_atraso = None

    for item in planilha.to_dict("records"):
        rotulo = _texto(item.get("servico"))
        chave = _chave_nome(rotulo)
        if chave:
            contagem[chave] += 1
            rotulos.setdefault(chave, rotulo)

        codigo = _texto(item.get("codigo"))
        # São códigos numéricos de serviço, não textos do campo 'Descrição'.
        if re.fullmatch(r"\d+", codigo):
            codigos.add(codigo)

        atraso = _prazo_excedido(item)
        if atraso is not None and atraso > 0:
            if maior_atraso is None or atraso > maior_atraso["dias"]:
                maior_atraso = {
                    "os": _texto(item.get("os")),
                    "dias": int(atraso) if atraso.is_integer() else round(atraso, 2),
                }

    if contagem:
        lider = sorted(
            contagem,
            key=lambda chave: (-contagem[chave], chave),
        )[0]
        critico = {
            "descricao": rotulos[lider],
            "quantidade": contagem[lider],
        }
    else:
        critico = {"descricao": "—", "quantidade": 0}

    return {
        "total_servicos": len(planilha),
        "servico_critico": critico,
        "maior_prazo_excedido": maior_atraso,
        "tipos_desdobramento": len(contagem),
        "codigos_unicos": sorted(codigos, key=lambda codigo: (int(codigo), codigo)),
    }
