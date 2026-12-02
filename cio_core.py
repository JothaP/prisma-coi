"""CIO V0.1: motores transparentes, sem chamadas externas ou escrita."""
from __future__ import annotations
import unicodedata
import pandas as pd

VERSION = "0.1.0"
KEYS = ["municipio", "localidade"]

def norm(value):
    if pd.isna(value):
        return ""
    return " ".join(unicodedata.normalize("NFKD", str(value))
                    .encode("ascii", "ignore").decode().upper().split())

def prepare(df, required, date_cols):
    missing = set(required) - set(df.columns)
    if missing:
        raise ValueError("Colunas ausentes: " + ", ".join(sorted(missing)))
    d = df[required].copy()
    for c in KEYS:
        d[c] = d[c].map(norm)
    for c in date_cols:
        d[c] = pd.to_datetime(d[c], format="mixed", dayfirst=True, errors="coerce")
    valid = d[KEYS].ne("").all(axis=1)
    for c in date_cols:
        valid &= d[c].notna()
    return d.loc[valid].copy(), int((~valid).sum())

def complaints(df, reference, coverage_start, complete):
    """Dia encerrado vs. quatro dias equivalentes anteriores; sem previsão."""
    cols = KEYS + ["os", "data"]
    d, rejected = prepare(df, cols, ["data"])
    d["os"] = d["os"].astype("string").str.strip()
    bad = d["os"].isna() | d["os"].eq("").fillna(True)
    rejected += int(bad.sum())
    d = d.loc[~bad].copy()
    d["data"] = d["data"].dt.normalize()
    # Conflitos na identidade da OS são descartados, nunca escolhidos arbitrariamente.
    d = d.drop_duplicates()
    conflicts = d["os"].duplicated(keep=False)
    rejected += int(conflicts.sum())
    d = d.loc[~conflicts]
    ref = pd.Timestamp(reference).normalize()
    days = [ref - pd.Timedelta(days=7*i) for i in range(1, 5)]
    usable = bool(complete and pd.Timestamp(coverage_start) <= min(days) and rejected == 0)
    d = d[d["data"].between(pd.Timestamp(coverage_start), ref)]
    counts = d.groupby(KEYS + ["data"]).size()
    rows = []
    for key in d[KEYS].drop_duplicates().itertuples(index=False, name=None):
        today = int(counts.get((*key, ref), 0))
        baseline = [int(counts.get((*key, day), 0)) for day in days]
        if not usable:
            status, mean = "Histórico não validado", None
        else:
            mean = sum(baseline)/4
            status = ("Aumento de reclamações" if today >= 3 and today >= 2*mean
                      and today-mean >= 3 else "Sem desvio pelo critério")
        rows.append(dict(zip(KEYS, key), reclamacoes=today, media=mean,
                         status_reclamacoes=status))
    return pd.DataFrame(rows, columns=KEYS+["reclamacoes","media","status_reclamacoes"]), rejected, usable

def pressure(df, reference, threshold=10.0, freshness_hours=24):
    cols = KEYS + ["logger", "data", "pressao"]
    d, rejected = prepare(df, cols, ["data"])
    d["logger"] = d["logger"].astype("string").str.strip()
    d["pressao"] = pd.to_numeric(d["pressao"].astype(str).str.replace(",", ".", regex=False), errors="coerce")
    valid = d["logger"].notna() & d["logger"].ne("").fillna(False) & d["pressao"].notna()
    valid &= d["pressao"].abs().lt(float("inf"))
    rejected += int((~valid).sum())
    d = d.loc[valid].drop_duplicates()
    # Um logger com localização conflitante ou leituras conflitantes no mesmo instante.
    loc = d[KEYS+["logger"]].drop_duplicates()
    conflict = set(loc.loc[loc["logger"].duplicated(keep=False), "logger"])
    conflict |= set(d.loc[d.duplicated(["logger","data"], keep=False), "logger"])
    rejected += int(d["logger"].isin(conflict).sum())
    d = d.loc[~d["logger"].isin(conflict)]
    end = pd.Timestamp(reference).normalize() + pd.Timedelta(days=1)
    d = d[d["data"] < end].sort_values("data").drop_duplicates("logger", keep="last")
    d["recente"] = (end-d["data"]) <= pd.Timedelta(hours=freshness_hours)
    d["baixo"] = d["recente"] & (d["pressao"] < threshold)
    rows = []
    for key, g in d.groupby(KEYS):
        rows.append(dict(zip(KEYS,key), loggers=int(len(g)), recentes=int(g["recente"].sum()),
                         abaixo=int(g["baixo"].sum()), ultima_medicao=g["data"].max()))
    return pd.DataFrame(rows,columns=KEYS+["loggers","recentes","abaixo","ultima_medicao"]), rejected

def events(df, reference):
    cols = KEYS+["evento","data"]
    d, rejected = prepare(df, cols, ["data"])
    d["evento"] = d["evento"].astype("string").str.strip()
    valid = d["evento"].notna() & d["evento"].ne("").fillna(False)
    rejected += int((~valid).sum())
    d = d.loc[valid].drop_duplicates()
    d = d[d["data"].dt.normalize() == pd.Timestamp(reference).normalize()]
    return d.groupby(KEYS).size().rename("registros_eventos").reset_index(), rejected

def supervisor(c, p, e):
    """Correlaciona sinais por localidade; não estabelece causalidade."""
    result = c.merge(p, on=KEYS, how="outer").merge(e, on=KEYS, how="outer")
    def interpret(row):
        complaint = row.get("status_reclamacoes") == "Aumento de reclamações"
        low = pd.notna(row.get("abaixo")) and row["abaixo"] > 0
        event = pd.notna(row.get("registros_eventos")) and row["registros_eventos"] > 0
        if complaint and low:
            return "Priorizar investigação", "Revisar pressão e reclamações; verificar relação hidráulica em campo."
        if low:
            return "Atenção à pressão", "Validar leitura e histórico do logger; verificar recuperação."
        if complaint:
            return "Atenção às reclamações", "Verificar concentração e eventos; avaliar mapeamento."
        if event:
            return "Evento registrado", "Verificar impacto e recuperação; vínculo ainda não demonstrado."
        return "Sem sinal pelos critérios disponíveis", "Verificar cobertura e atualidade; ausência de sinal não implica normalidade."
    if result.empty:
        return result.assign(prioridade=pd.Series(dtype=str), recomendacao=pd.Series(dtype=str))
    result[["prioridade","recomendacao"]] = result.apply(interpret,axis=1,result_type="expand")
    order = {"Priorizar investigação":0,"Atenção à pressão":1,"Atenção às reclamações":2,"Evento registrado":3}
    return result.assign(_rank=result["prioridade"].map(order).fillna(4)).sort_values("_rank").drop(columns="_rank").reset_index(drop=True)
