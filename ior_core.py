"""Rotinas analíticas da IOR V0.1. Nenhuma dependência do Farol ou da interface."""
from datetime import date, datetime, timedelta
from io import BytesIO
import math
import re
import unicodedata

import numpy as np
import pandas as pd
from openpyxl import load_workbook

FUSO = "America/Sao_Paulo"
REC_COLS = ["os_id", "matricula", "emitido_em", "cidade", "bairro", "status", "servico", "latitude", "longitude"]
EV_COLS = ["id", "cidade", "ativo", "servico", "status", "inicio", "previsto", "fim", "areas"]
INICIO_BASE = date(2026, 8, 1)
FIM_BASE = date(2026, 12, 25)


def texto(x):
    if x is None or pd.isna(x):
        return ""
    if isinstance(x, (float, np.floating)) and x.is_integer():
        return str(int(x))
    return str(x).strip()


def normalizar(x):
    return re.sub(r"[^A-Z0-9]+", " ", unicodedata.normalize("NFKD", texto(x)).encode("ascii", "ignore").decode().upper()).strip()


def instante(x):
    if x is None or not texto(x):
        return pd.NaT
    try:
        if isinstance(x, (datetime, date, pd.Timestamp)):
            t = pd.Timestamp(x)
        else:
            raw = re.sub(r"h$", "", texto(x), flags=re.I).strip()
            t = pd.Timestamp(pd.to_datetime(raw, dayfirst=True, errors="raise"))
        return t.tz_localize(FUSO) if t.tzinfo is None else t.tz_convert(FUSO)
    except (ValueError, TypeError, OverflowError):
        return pd.NaT


def numero(x):
    try:
        v = float(texto(x).replace(",", "."))
        return v if math.isfinite(v) else None
    except (ValueError, TypeError):
        return None


def tabela_excel(conteudo, exigidas):
    livro = load_workbook(BytesIO(conteudo), read_only=True, data_only=True)
    try:
        for aba in livro:
            linhas = aba.iter_rows(values_only=True)
            for i, linha in enumerate(linhas):
                if i > 20:
                    break
                colunas = [texto(v) for v in linha]
                if set(exigidas).issubset(colunas):
                    return pd.DataFrame([dict(zip(colunas, l)) for l in linhas])
        raise ValueError("Colunas obrigatórias não localizadas: " + ", ".join(exigidas))
    finally:
        livro.close()


def ler_reclamacoes(conteudo):
    m = {"Nº da O.S": "os_id", "Matrícula": "matricula", "Data Emissão": "emitido_em",
         "Cidade": "cidade", "Bairro": "bairro", "Situação": "status", "Serviço Solicitado": "servico",
         "Latitude": "latitude", "Longitude": "longitude"}
    dados = tabela_excel(conteudo, m.keys())[list(m)].rename(columns=m)
    for c in ("os_id", "matricula", "servico"):
        dados[c] = dados[c].map(texto)
    for c in ("cidade", "bairro", "status"):
        dados[c] = dados[c].map(normalizar)
    dados["bairro"] = dados["bairro"].replace("", "NÃO INFORMADO")
    dados["emitido_em"] = dados["emitido_em"].map(instante)
    dados = dados[dados.os_id.str.fullmatch(r"\d+") & dados.emitido_em.notna()].copy()
    for c, limite in (("latitude", 90), ("longitude", 180)):
        dados[c] = dados[c].map(numero)
        dados[c] = dados[c].where(dados[c].abs() <= limite)
    return dados[REC_COLS].drop_duplicates("os_id", keep="last").reset_index(drop=True)


def ler_eventos_completos(conteudo):
    """Projeção operacional de todos os eventos, sem colunas pessoais ou de clientes."""
    m = {"ID": "id", "Cidade": "cidade", "Código do Ativo": "ativo", "Serviço": "servico",
         "Status": "status", "Início": "inicio", "Prev. Término": "previsto",
         "Término Real": "fim", "Áreas Impactadas": "areas"}
    dados = tabela_excel(conteudo, m.keys())[list(m)].rename(columns=m)
    for c in ["id", "ativo", "servico", "areas"]:
        dados[c] = dados[c].map(texto)
    dados["cidade"] = dados["cidade"].map(normalizar)
    dados["status"] = dados["status"].map(normalizar)
    for c in ["inicio", "previsto", "fim"]:
        dados[c] = pd.to_datetime(dados[c].map(instante), utc=True, errors="coerce").dt.tz_convert(FUSO)
    dados = dados[(dados.id != "") & dados.inicio.notna()].copy()
    return dados[EV_COLS].drop_duplicates("id", keep="last").reset_index(drop=True)


def eventos_abastecimento(dados):
    """Mantém cancelados para consulta, exclui esgotamento dos indicadores de água."""
    return dados[~dados.servico.map(normalizar).str.contains(r"ESGOTO|ESGOTAMENTO", regex=True)].copy()


def ler_eventos(conteudo):
    return eventos_abastecimento(ler_eventos_completos(conteudo))


def ler_eventos_csv(conteudo):
    """Lê o histórico versionado, sem alterar os IDs, datas ou campos vazios."""
    dados = pd.read_csv(BytesIO(conteudo), dtype=str, keep_default_na=False, encoding="utf-8")
    if list(dados.columns) != EV_COLS:
        raise ValueError("Estrutura do histórico de eventos inválida.")
    if dados.empty or dados.id.str.strip().eq("").any() or dados.id.duplicated().any():
        raise ValueError("Histórico vazio ou identificadores inválidos/duplicados.")
    for c in ["inicio", "previsto", "fim"]:
        original = dados[c]
        data = pd.to_datetime(original, utc=True, format="ISO8601", errors="coerce").dt.tz_convert(FUSO)
        if (original.str.strip().ne("") & data.isna()).any() or (c == "inicio" and data.isna().any()):
            raise ValueError("Data inválida no histórico de eventos.")
        dados[c] = data
    return dados


def datas_periodo(inicio, fim):
    return pd.Timestamp(inicio, tz=FUSO), pd.Timestamp(fim + timedelta(days=1), tz=FUSO)


def bairros_evento(areas, bairros):
    """Correspondência conservadora de nomes inteiros; não infere parentesco entre bairros."""
    s = normalizar(areas)
    candidatos = sorted({normalizar(x) for x in bairros if normalizar(x) and normalizar(x) != "NAO INFORMADO"}, key=len, reverse=True)
    achados = set()
    for b in candidatos:
        p = r"(?<![A-Z0-9])" + re.escape(b) + r"(?![A-Z0-9])"
        if re.search(p, s):
            achados.add(b)
            s = re.sub(p, " ", s)
    return achados


def filtrar_eventos(eventos, inicio, fim, cidade, bairro, bairros):
    a, b = datas_periodo(inicio, fim)
    e = eventos[eventos.cidade.eq(normalizar(cidade))].copy()
    fim_valido = e.fim.notna() & (e.fim >= e.inicio)
    e = e[(e.inicio < b) & ((e.inicio >= a) | (fim_valido & (e.fim >= a)))].copy()
    e["bairros_reconhecidos"] = e.areas.map(lambda x: bairros_evento(x, bairros))
    e["cancelado"] = e.status.str.contains("CANCEL", na=False)
    if bairro:
        e = e[e.bairros_reconhecidos.map(lambda x: normalizar(bairro) in x)].copy()
    return e


def resumo_rec(r):
    mats = r.matricula.fillna("").astype(str)
    validas = mats[mats != ""]
    por_mat = validas.value_counts()
    return {
        "reclamacoes": len(r),
        "matriculas": int(len(por_mat)),
        "reincidentes": int((por_mat >= 2).sum()),
        "bairros": int(r.bairro.nunique()),
    }


def coordenadas_validas(r, cidade):
    coords = r[["latitude", "longitude"]].apply(pd.to_numeric, errors="coerce").dropna()
    coords = coords[coords.latitude.between(-90, 90) & coords.longitude.between(-180, 180)]
    # Limite territorial aproximado apenas para evitar pontos grosseiramente deslocados.
    if normalizar(cidade) == "TERESINA":
        coords = coords[coords.latitude.between(-5.55, -4.55) & coords.longitude.between(-43.15, -42.2)]
    return coords


def proximos(cadastro, r, cidade, raio=1000):
    """Distância a pelo menos uma reclamação válida; proximidade não prova conexão hidráulica."""
    pontos = coordenadas_validas(r, cidade)
    saida = []
    if pontos.empty:
        return pd.DataFrame(columns=["Identificação", "ID de origem", "Distância mínima (m)", "Reclamações no raio"])
    la, lo = np.radians(pontos.latitude.to_numpy()), np.radians(pontos.longitude.to_numpy())
    for _, item in cadastro.iterrows():
        mun = normalizar(item.get("MUNICIPIO"))
        if mun != normalizar(cidade):
            continue
        y, x = numero(item.get("LATITUDE")), numero(item.get("LONGITUDE"))
        if y is None or x is None or abs(y) > 90 or abs(x) > 180:
            continue
        y, x = np.radians(y), np.radians(x)
        h = np.sin((la-y)/2)**2 + np.cos(la)*np.cos(y)*np.sin((lo-x)/2)**2
        d = 6371000 * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
        saida.append({"Identificação": texto(item.get("IDENTIFICACAO_ATIVO")),
                      "ID de origem": texto(item.get("ID_LOGGER", item.get("ID_POCO"))),
                      "Distância mínima (m)": int(round(float(d.min()))),
                      "Reclamações no raio": int((d <= raio).sum())})
    return pd.DataFrame(saida, columns=["Identificação", "ID de origem", "Distância mínima (m)", "Reclamações no raio"]).sort_values(["Distância mínima (m)", "Identificação"])


def contar_rec_eventos(eventos, rec):
    """O.S. registradas durante a duração real do evento nas áreas reconhecidas.
    Ausência de término real/área reconhecida deixa a quantidade indisponível.
    Não atribui causalidade e não soma contagens de eventos sobrepostos.
    """
    por_bairro = rec.bairro.map(normalizar)
    resultado = []
    for _, ev in eventos.iterrows():
        if ev.cancelado or not ev.bairros_reconhecidos or pd.isna(ev.fim) or ev.fim < ev.inicio:
            resultado.append(None)
        else:
            resultado.append(int((por_bairro.isin(ev.bairros_reconhecidos) &
                                  rec.emitido_em.between(ev.inicio, ev.fim)).sum()))
    return pd.Series(resultado, index=eventos.index, dtype="Int64")
