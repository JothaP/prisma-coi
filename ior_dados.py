"""Leitura privada, paginada, do histórico experimental. Nenhuma escrita no Farol."""
import pandas as pd
from ior_core import REC_COLS, datas_periodo, FUSO
from prisma_backend import _tabela

TABELA = "ior_teste_reclamacoes"


def consultar_reclamacoes(inicio, fim, cidade):
    a, b = datas_periodo(inicio, fim)
    itens = []
    offset = 0
    # A ordem estável evita perder registros entre páginas; neste experimento a carga é estática.
    while True:
        lote = _tabela(TABELA, params={
            "select": ",".join(REC_COLS), "cidade": "eq." + cidade,
            "and": f"(emitido_em.gte.{a.isoformat()},emitido_em.lt.{b.isoformat()})",
            "order": "emitido_em.asc,os_id.asc", "limit": "1000", "offset": str(offset),
        })
        if not isinstance(lote, list):
            raise ValueError("Resposta inválida do histórico.")
        itens.extend(lote)
        if len(lote) < 1000:
            break
        offset += len(lote)
    dados = pd.DataFrame(itens, columns=REC_COLS)
    dados["emitido_em"] = pd.to_datetime(dados.emitido_em, utc=True, errors="coerce").dt.tz_convert(FUSO)
    if dados.os_id.duplicated().any():
        raise ValueError("Consulta inconsistente: identificadores repetidos. Atualize a consulta.")
    return dados
