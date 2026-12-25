"""Reconhecimento conservador de recipientes operacionais do Farol.

Uma ficha (etiqueta) pertence a um recipiente físico/operacional e NÃO à
fotografia momentânea do conjunto de O.S. que ele contém. Identidades
históricas são consultadas apenas; esta rotina nunca altera fichas, vínculos,
movimentações ou banco de dados.

Toda associação exige compatibilidade territorial e correspondência única.
Em casos de fusão, divisão, múltiplas fichas ou deslocamento não inequívoco,
retorna revisão manual, sem substituir o acompanhamento de outra área.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict


RAIO_OS_METROS = 750
RAIO_RECIPIENTE_METROS = 120
RAIO_CONFLITO_METROS = 350


def _normalizar(texto):
    s = unicodedata.normalize("NFKD", str(texto or "").upper().strip())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9]+", " ", s)).strip()


def _bairros(texto):
    return frozenset(
        _normalizar(parte) for parte in re.split(r"[,;/|]+", str(texto or ""))
        if _normalizar(parte)
    )


def _os(valores):
    if isinstance(valores, (list, tuple, set, frozenset)):
        partes = valores
    else:
        partes = str(valores or "").split(";")
    return frozenset(str(x).strip() for x in partes if str(x).strip())


def _distancia(lat1, lon1, lat2, lon2):
    try:
        a, b, c, d = map(float, (lat1, lon1, lat2, lon2))
        if not all(math.isfinite(n) for n in (a, b, c, d)):
            return None
        if not (-90 <= a <= 90 and -90 <= c <= 90
                and -180 <= b <= 180 and -180 <= d <= 180):
            return None
        a, c, b, d = map(math.radians, (a, c, b, d))
        delta_lat, delta_lon = c - a, d - b
        seno = math.sin(delta_lat / 2) ** 2 + (
            math.cos(a) * math.cos(c) * math.sin(delta_lon / 2) ** 2
        )
        return 6371000.0 * 2 * math.asin(min(1.0, math.sqrt(seno)))
    except (ValueError, TypeError, OverflowError):
        return None


def _encerrada(ficha):
    return (
        str(ficha.get("finalizado", "")).strip().casefold() == "sim"
        or str(ficha.get("status", "")).strip().casefold().startswith("conclu")
    )


def _possivel(contexto, vinculo, ficha):
    cidade = _normalizar(contexto.get("municipio"))
    if not cidade or cidade != _normalizar(vinculo.get("municipio")):
        return None
    if contexto.get("multiplos_municipios"):
        return None
    distancia = _distancia(
        contexto.get("latitude"), contexto.get("longitude"),
        vinculo.get("latitude"), vinculo.get("longitude"),
    )
    novas, antigas = _os(contexto.get("os")), _os(vinculo.get("os_origem"))
    # Uma concentração pode crescer por encadeamento e deslocar o centro.
    # O conjunto integral anterior identifica a ficha mesmo após a conclusão.
    # A comparação é com as O.S. do grupo, nunca com as de um evento.
    integral = len(antigas) >= 3 and antigas < novas
    if distancia is None or (distancia > RAIO_OS_METROS and not integral):
        return None

    iguais = len(novas & antigas)
    # Evidência objetiva da continuidade: saída, entrada ou substituição
    # parcial de O.S. da área. Não exige acréscimo nem ficha em aberto.
    por_os = integral or (
        len(novas) >= 2 and len(antigas) >= 2 and iguais >= 2
        and iguais * 2 >= len(novas) and iguais * 2 >= len(antigas)
    )
    # Substituição completa de O.S. exige identidade geográfica e
    # territorial muito forte, ficha ainda aberta e proximidade estrita.
    bairros_novos = _bairros(contexto.get("bairros"))
    bairros_antigos = _bairros(vinculo.get("bairros"))
    por_ancora = (
        distancia <= RAIO_RECIPIENTE_METROS
        and not _encerrada(ficha)
        and bool(bairros_novos)
        and bairros_novos == bairros_antigos
    )
    if not por_os and not por_ancora:
        return None
    return {
        "evento_id": str(vinculo["evento_id"]),
        "chave_anterior": str(vinculo["chave"]),
        "motivo": "os" if por_os else "ancora",
        "os_em_comum": iguais,
        "distancia_m": round(distancia),
        "_prioridade": (
            1 if por_os else 0,
            iguais,
            min(iguais / len(novas), iguais / len(antigas))
            if novas and antigas else 0,
            -distancia,
        ),
    }


def reconhecer_recipientes(contextos, vinculos, fichas):
    """Devolve (reconhecidos, revisar), sem gravação e sem reutilização cruzada.

    `reconhecidos[codigo]` guarda ID da ficha já existente. Nunca associa
    uma ficha a duas concentrações ativas; chaves exatas reservam suas fichas.
    Uma dúvida entre dois recipientes/fichas desativa a associação automática.
    """
    if not contextos or not vinculos or not fichas:
        return {}, {}

    fichas_id = {str(k): v for k, v in fichas.items()}
    vinculos_validos = [
        v for v in vinculos
        if str(v.get("chave", "")).strip()
        and str(v.get("evento_id", "")).strip() in fichas_id
    ]
    por_chave = {
        str(v["chave"]).strip(): v for v in vinculos_validos
    }
    ocupados = set()
    pendentes = {}
    for codigo, contexto in contextos.items():
        atual = por_chave.get(str(contexto.get("chave", "")).strip())
        if atual:
            ocupados.add(str(atual["evento_id"]))
        else:
            pendentes[str(codigo)] = contexto
    if not pendentes:
        return {}, {}

    candidaturas = {}
    revisoes = {}
    candidatos_por_ficha = defaultdict(set)
    for codigo, contexto in pendentes.items():
        # Não usar ficha de outra concentração que continua ativa.
        alternativas = {}
        for vinculo in vinculos_validos:
            id_ficha = str(vinculo["evento_id"])
            if id_ficha in ocupados:
                continue
            opcao = _possivel(contexto, vinculo, fichas_id[id_ficha])
            if opcao is None:
                continue
            anterior = alternativas.get(id_ficha)
            if anterior is None or opcao["_prioridade"] > anterior["_prioridade"]:
                alternativas[id_ficha] = opcao

        if not alternativas:
            continue
        if len(alternativas) != 1:
            revisoes[codigo] = "Múltiplas fichas históricas possíveis"
            continue

        opcao = next(iter(alternativas.values()))
        id_ficha = opcao["evento_id"]
        # Duas concentrações atuais muito próximas da mesma ficha histórica
        # são uma possível divisão, não dois recipientes de identidade igual.
        concorrentes = [
            outro for id_outro, outro in pendentes.items()
            if id_outro != codigo
            and _normalizar(outro.get("municipio")) ==
            _normalizar(contexto.get("municipio"))
            and (
                (dist := _distancia(
                    outro.get("latitude"), outro.get("longitude"),
                    contexto.get("latitude"), contexto.get("longitude"),
                )) is not None and dist <= RAIO_CONFLITO_METROS
            )
            and _bairros(outro.get("bairros")) == _bairros(contexto.get("bairros"))
        ]
        if opcao["motivo"] == "ancora" and concorrentes:
            revisoes[codigo] = "Concentrações próximas exigem identificação individual"
            continue

        candidaturas[codigo] = opcao
        candidatos_por_ficha[id_ficha].add(codigo)

    reconhecidos = {}
    for codigo, opcao in candidaturas.items():
        if len(candidatos_por_ficha[opcao["evento_id"]]) != 1:
            revisoes[codigo] = "Ficha histórica candidata a mais de uma concentração"
            continue
        reconhecidos[codigo] = {
            chave: valor for chave, valor in opcao.items()
            if chave != "_prioridade"
        }
    return reconhecidos, revisoes
