"""Núcleo puro do espelho PyDeck do Farol Operacional M3.

Reproduz a concentração espacial do Módulo 3 (grade e union-find, limiar
mínimo, ordem dos grupos, separação THE/API/TIM e exceção Chapadinha Sul).
Não importa página Streamlit nem grava dados.
"""
from __future__ import annotations

import math
from datetime import date
import pandas as pd

from farol_regionais_api import unidade_operacional_os
from farol_v3_nucleo_teste import data_valida, numero_coord, distancia_m


COLUNAS_PONTOS = [
    "Nº da O.S", "Matrícula", "Cidade", "Bairro",
    "Latitude", "Longitude", "Status OS", "Dt. Emissão",
    "Serviço Executado", "Endereço",
]
COLUNAS_CONCENTRACAO = [
    "ID_CONCENTRACAO", "GRUPO", "LATITUDE", "LONGITUDE",
    "QTD_OS", "QTD_MATRICULAS", "BAIRROS",
]
RAIO_M3 = 750
MIN_OS_M3 = 3


def coordenada_valida(valor, *, latitude):
    """Iguala a rejeição de coordenadas nulas usada no Farol de produção."""
    numero = numero_coord(valor, latitude=latitude)
    return numero if numero is not None and numero != 0 else None


def validar_pontos(df):
    """Não altera a base, somente converte e valida coordenadas em memória."""
    if df is None:
        raise ValueError("Fonte PONTOS indisponível.")
    ausentes = [c for c in COLUNAS_PONTOS if c not in df.columns]
    if ausentes:
        raise ValueError("Colunas ausentes na fonte PONTOS: " + ", ".join(ausentes))
    out = df.reindex(columns=COLUNAS_PONTOS).copy().fillna("")
    out["Latitude"] = out["Latitude"].map(lambda v: coordenada_valida(v, latitude=True))
    out["Longitude"] = out["Longitude"].map(lambda v: coordenada_valida(v, latitude=False))
    out["_data"] = out["Dt. Emissão"].map(data_valida)
    out["_unidade"] = [
        unidade_operacional_os(cid, bairro)
        for cid, bairro in zip(out["Cidade"], out["Bairro"])
    ]
    return out


def filtrar_periodo(df, inicio: date | None, fim: date | None):
    if df.empty or (inicio is None and fim is None):
        return df.copy()
    if inicio is None or fim is None or inicio > fim:
        raise ValueError("Período inválido.")
    datas = df["_data"].map(lambda x: x.date() if pd.notna(x) else None)
    return df.loc[datas.map(lambda x: x is not None and inicio <= x <= fim)].copy()


def criar_concentracoes(df_pontos, raio_m=RAIO_M3, minimo_os=MIN_OS_M3):
    """Mesma lógica de agrupamento de M3; IDs nunca utilizados como chave persistente."""
    df = df_pontos.copy()
    df["_lat"] = df["Latitude"].map(lambda v: coordenada_valida(v, latitude=True))
    df["_lon"] = df["Longitude"].map(lambda v: coordenada_valida(v, latitude=False))
    df = df.dropna(subset=["_lat", "_lon"]).reset_index(drop=True)
    if df.empty:
        df["_grupo"] = pd.Series(dtype="int64")
        return pd.DataFrame(columns=COLUNAS_CONCENTRACAO), df
    unidade = [
        unidade_operacional_os(cid, bairro)
        for cid, bairro in zip(df["Cidade"], df["Bairro"])
    ]
    lat_step = raio_m / 111320.0
    lon_step = raio_m / (111320.0 * max(0.2, math.cos(math.radians(float(df["_lat"].mean())))))
    buckets = {}
    for idx, r in df.iterrows():
        celula = (int(math.floor(r["_lat"] / lat_step)), int(math.floor(r["_lon"] / lon_step)))
        buckets.setdefault(celula, []).append(idx)
    parent = list(range(len(df)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        raiz_a, raiz_b = find(a), find(b)
        if raiz_a != raiz_b:
            parent[raiz_b] = raiz_a

    for (cx, cy), indices in buckets.items():
        candidatos = [
            j for dx in (-1, 0, 1) for dy in (-1, 0, 1)
            for j in buckets.get((cx + dx, cy + dy), [])
        ]
        for i in indices:
            for j in candidatos:
                if j <= i or unidade[i] != unidade[j]:
                    continue
                if distancia_m(df.at[i, "_lat"], df.at[i, "_lon"],
                               df.at[j, "_lat"], df.at[j, "_lon"]) <= raio_m:
                    union(i, j)
    df["_grupo"] = [find(i) for i in range(len(df))]
    contagem = df.groupby("_grupo").size()
    df = df[df["_grupo"].isin(contagem[contagem >= minimo_os].index)].copy()
    if df.empty:
        return pd.DataFrame(columns=COLUNAS_CONCENTRACAO), df
    resultado = []
    for grupo, bloco in df.groupby("_grupo"):
        bairros = sorted({str(b).strip().upper() for b in bloco["Bairro"] if str(b).strip()})
        resultado.append({
            "ID_CONCENTRACAO": f"C{len(resultado) + 1:03d}",
            "GRUPO": grupo,
            "LATITUDE": float(bloco["_lat"].mean()),
            "LONGITUDE": float(bloco["_lon"].mean()),
            "QTD_OS": len(bloco),
            "QTD_MATRICULAS": bloco["Matrícula"].replace("", pd.NA).dropna().nunique(),
            "BAIRROS": ", ".join(bairros),
        })
    cdf = (
        pd.DataFrame(resultado, columns=COLUNAS_CONCENTRACAO)
        .sort_values(["QTD_OS", "QTD_MATRICULAS"], ascending=False)
        .reset_index(drop=True)
    )
    contador = {"THE": 0, "API": 0, "TIM": 0}
    novos_ids = []
    for _, c in cdf.iterrows():
        grupo = df[df["_grupo"] == c["GRUPO"]]
        r = grupo.iloc[0]
        abrangencia = unidade_operacional_os(r.get("Cidade", ""), r.get("Bairro", ""))
        contador[abrangencia] += 1
        novos_ids.append(f"{abrangencia} C{contador[abrangencia]:03d}")
    cdf["ID_CONCENTRACAO"] = novos_ids
    return cdf, df


def ordenar_os_proximas(df, latitude, longitude, raio_m=750):
    """Calcula Haversine em memória, sem escrita e sem inferir vínculos."""
    if df.empty:
        return df.assign(distancia_m=pd.Series(dtype=float))
    validos = df.dropna(subset=["Latitude", "Longitude"]).copy()
    validos["distancia_m"] = [
        distancia_m(latitude, longitude, lat, lon)
        for lat, lon in zip(validos["Latitude"], validos["Longitude"])
    ]
    return (
        validos[validos["distancia_m"] <= raio_m]
        .sort_values("distancia_m").reset_index(drop=True)
    )
