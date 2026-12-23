"""Regras puras copiadas do Farol para o laboratório, sem executar a página.
O teste de equivalência detecta divergências em relação ao Módulo 3.
"""
from datetime import date, datetime
import math
import re
import unicodedata

import pandas as pd
from farol_regionais_api import unidade_operacional_os as unidade_da_cidade_farol


RAIO_CONCENTRACAO_PADRAO = 750


MINIMO_OS_CONCENTRACAO_PADRAO = 3


def normalizar_texto(valor):
    if valor is None:
        return ""
    texto = str(valor).strip().upper()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"\s+", " ", texto)
    return texto.strip()


def parse_float(valor):
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return None
    texto = str(valor).strip().replace(" ", "")
    if not texto:
        return None
    try:
        # Trata 5,1234 e 5.1234, além de 1.234,56.
        if "," in texto and "." in texto:
            if texto.rfind(",") > texto.rfind("."):
                texto = texto.replace(".", "").replace(",", ".")
            else:
                texto = texto.replace(",", "")
        else:
            texto = texto.replace(",", ".")
        return float(texto)
    except Exception:
        return None


def distancia_metros(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
    try:
        lat1, lon1, lat2, lon2 = map(float, (lat1, lon1, lat2, lon2))
    except Exception:
        return None

    raio = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * raio * math.asin(min(1, math.sqrt(a)))


def limpar_nome_bairro(valor):
    """Chave única para O.S., eventos e feições, sem o rótulo genérico BAIRRO.

    Preserva o nome original de exibição em `bairro["nome"]` e remove apenas
    o prefixo isolado no começo, nunca a palavra dentro do nome do bairro.
    """
    texto = normalizar_texto(valor)
    texto = re.sub(r"\s*\(\s*PARCIAL\s*\)\s*$", "", texto)
    texto = re.sub(
        r"^(?:BAIRROS?|SUB[\s-]*AREAS?|SUB[\s-]*REGIAO(?:ES)?)"
        r"(?:\s*[-–—:]\s*|\s+)", "", texto
    )
    # Trata Villa Inglesa e Vila Inglesa como a mesma localidade, sem
    # aproximar nomes de bairros diferentes nem alterar o rótulo original.
    texto = re.sub(r"\bVILLA\b", "VILA", texto)
    texto = re.sub(r"\s+", " ", texto).strip(" \t.,;:!?")
    return texto


def data_os_historico(valor):
    """Lê Dt. Emissão sem descartar datas sem hora; não inventa datas ausentes."""
    if isinstance(valor, (datetime, date, pd.Timestamp)):
        try:
            return pd.Timestamp(valor).date()
        except (ValueError, TypeError):
            return None
    texto = str(valor or "").strip()
    if not texto or texto.lower() in {"nan", "none", "nat", "-"}:
        return None
    for formato in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
                    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            continue
    try:
        valor_data = pd.to_datetime(texto, dayfirst=True, errors="coerce")
        return valor_data.date() if pd.notna(valor_data) else None
    except (ValueError, TypeError, OverflowError):
        return None


def filtrar_servicos_farol(pontos):
    """Restringe apenas a leitura do M3. A aba PONTOS permanece completa."""
    if "Serviço Executado" not in pontos:
        return pontos.iloc[:0].copy()
    # Aceita o código numérico e o formato Código/Descrição da base de atividades.
    # Extrai o primeiro código inteiro para não aceitar referências na descrição.
    servicos = pontos["Serviço Executado"].astype("string[python]")
    codigos = servicos.str.extract(r"(?<!\w)(\d{6})(?!\w|[.,]\d*[1-9])", expand=False)
    return pontos.loc[codigos.isin(("146003", "146008"))].copy()


CABECALHO_CONCENTRACOES = [
    "ID_CONCENTRACAO", "GRUPO", "LATITUDE", "LONGITUDE",
    "QTD_OS", "QTD_MATRICULAS", "BAIRROS",
]


def criar_concentracoes(df_pontos, raio_m=RAIO_CONCENTRACAO_PADRAO, minimo_os=MINIMO_OS_CONCENTRACAO_PADRAO):
    # Também protege o cálculo de alertas, que recebe a base completa.
    df = filtrar_servicos_farol(df_pontos)
    df["_lat"] = df["Latitude"].map(parse_float)
    df["_lon"] = df["Longitude"].map(parse_float)
    df = df.dropna(subset=["_lat", "_lon"]).reset_index(drop=True)
    if df.empty:
        # Há O.S. no período, mas nenhuma coordenada utilizável.
        # Mesmo sem registros, ambas as tabelas precisam manter seu esquema.
        df["_grupo"] = pd.Series(dtype="int64")
        return pd.DataFrame(columns=CABECALHO_CONCENTRACOES), df
    # Não agrupa pontos de unidades diferentes (THE / API / TIM).
    # Preserva a lógica de proximidade entre municípios da mesma unidade.
    unidades_os = [
        unidade_da_cidade_farol(cidade, bairro)
        for cidade, bairro in zip(df["Cidade"], df["Bairro"])
    ]

    # Grade geográfica para evitar comparação de todos contra todos.
    lat_step = raio_m / 111320.0
    lon_step = raio_m / (111320.0 * max(0.2, math.cos(math.radians(float(df["_lat"].mean())))))

    buckets = {}
    for idx, r in df.iterrows():
        cell = (int(math.floor(r["_lat"] / lat_step)), int(math.floor(r["_lon"] / lon_step)))
        buckets.setdefault(cell, []).append(idx)

    parent = list(range(len(df)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for cell, indices in buckets.items():
        cx, cy = cell
        candidatos = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                candidatos.extend(buckets.get((cx + dx, cy + dy), []))
        for i in indices:
            for j in candidatos:
                if j <= i or unidades_os[i] != unidades_os[j]:
                    continue
                d = distancia_metros(df.at[i, "_lat"], df.at[i, "_lon"], df.at[j, "_lat"], df.at[j, "_lon"])
                if d is not None and d <= raio_m:
                    union(i, j)

    df["_grupo"] = [find(i) for i in range(len(df))]
    contagens = df.groupby("_grupo").size()
    grupos_validos = contagens[contagens >= minimo_os].index.tolist()
    df = df[df["_grupo"].isin(grupos_validos)].copy()

    if df.empty:
        # Coordenadas válidas, mas nenhum grupo atingiu minimo_os.
        # Retornar colunas conhecidas para que a interface não falhe.
        return pd.DataFrame(columns=CABECALHO_CONCENTRACOES), df

    concentracoes = []
    for grupo, bloco in df.groupby("_grupo"):
        lat = bloco["_lat"].mean()
        lon = bloco["_lon"].mean()
        os_count = len(bloco)
        matriculas = bloco["Matrícula"].replace("", pd.NA).dropna().nunique()
        bairros = sorted({limpar_nome_bairro(x) for x in bloco["Bairro"] if str(x).strip()})
        concentracoes.append({
            "ID_CONCENTRACAO": f"C{len(concentracoes) + 1:03d}",
            "GRUPO": grupo,
            "LATITUDE": lat,
            "LONGITUDE": lon,
            "QTD_OS": os_count,
            "QTD_MATRICULAS": matriculas,
            "BAIRROS": ", ".join(bairros),
        })

    cdf = (pd.DataFrame(concentracoes, columns=CABECALHO_CONCENTRACOES)
           .sort_values(["QTD_OS", "QTD_MATRICULAS"], ascending=False)
           .reset_index(drop=True))
    # Numeração independente THE / API / TIM. O GRUPO é preservado para
    # vínculos das O.S., eventos, ativos e acompanhamentos já existentes.
    contador = {"THE": 0, "API": 0, "TIM": 0}
    novos_ids = []
    for _, concentracao in cdf.iterrows():
        grupo = df[df["_grupo"] == concentracao["GRUPO"]]
        cidade = str(grupo.iloc[0].get("Cidade", "")) if not grupo.empty else ""
        bairro = str(grupo.iloc[0].get("Bairro", "")) if not grupo.empty else ""
        abrangencia = unidade_da_cidade_farol(cidade, bairro)
        contador[abrangencia] += 1
        novos_ids.append(f"{abrangencia} C{contador[abrangencia]:03d}")
    cdf["ID_CONCENTRACAO"] = novos_ids
    return cdf, df


def classificar_status_evento(valor):
    status = normalizar_texto(valor)
    if any(p in status for p in ("FINALIZ", "ENCERR", "CONCLUI", "CONCLUID", "NORMALIZ", "RESOLVID", "CANCELAD")):
        return "Finalizado", "#2eaa59"
    if "PENDENTE" in status:
        return "Pendente", "#FDE68A"  # Amarelo claro para eventos pendentes.
    if any(p in status for p in ("PROGRAM", "AGEND", "PREVIST", "PLANEJ")):
        return "Programado", "#f2b233"
    if any(p in status for p in ("ANDAMENTO", "EXECU", "INICIAD", "ATIVO", "ABERTO", "OCORRENCIA", "EM CURSO")):
        return "Em andamento", "#e04747"
    return "Status não classificado", "#8b95a7"


def normalizar_coordenada(valor, tipo="lat"):
    n = parse_float(valor)
    if n is None or not math.isfinite(n) or n == 0:
        return None
    if tipo == "lat" and not (-90 <= n <= 90):
        return None
    if tipo == "lon" and not (-180 <= n <= 180):
        return None
    return round(float(n), 6)
