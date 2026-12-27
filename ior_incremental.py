"""Prévia somente em memória de lotes já normalizados. Sem gravação no Farol."""
from ior_core import EV_COLS, REC_COLS


def diferencas(armazenado,lote,tipo):
    colunas={'eventos':EV_COLS,'reclamacoes':REC_COLS}[tipo]
    chave=colunas[0]
    def validar(df):
        dados=df[colunas].copy()
        dados[chave]=dados[chave].fillna('').astype(str).str.strip()
        if dados[chave].eq('').any() or dados[chave].duplicated().any():
            raise ValueError('Identificadores ausentes ou duplicados no lote.')
        return dados.set_index(chave)
    antigo,novo=validar(armazenado),validar(lote)
    existentes=novo.index.intersection(antigo.index)
    a,b=antigo.loc[existentes],novo.loc[existentes]
    iguais=(a.eq(b).fillna(False)|(a.isna()&b.isna())).all(axis=1)
    return {'novos':novo.loc[~novo.index.isin(existentes)].reset_index(),
            'alterados':b.loc[~iguais].reset_index(),'inalterados':int(iguais.sum())}
