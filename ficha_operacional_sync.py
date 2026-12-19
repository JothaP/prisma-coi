"""Sincronização opt-in após importações. Uma gravação condicional por projeto."""
from datetime import datetime
from zoneinfo import ZoneInfo
from ficha_operacional_core import normalize_project, hoje_operacional
from ficha_operacional_integracoes import resumir_farol, resumir_pressao

FONTES = {"farol": "Reclamações", "pressao": "Pressões"}
CAMPOS = {"_dia":"reclamacoes_dia", "_min":"pressao_minima", "_med":"pressao_media",
          "_max":"pressao_maxima", "_per":"periodo_afericoes"}


def aplicar(projeto, fonte, base, equivalencias, instante):
    p = normalize_project(projeto)
    totais = dict(atualizadas=0, pendentes=0, protegidas=0)
    if not p.get("sincronizar") or p["demonstracao"]:
        return p, totais
    for ficha in p["fichas"]:
        meta = ficha.setdefault("integracao", {})
        if fonte in meta.get("proteger", []):
            totais["protegidas"] += 1
            continue
        bairros = ficha["bairros"]
        if fonte == "farol":
            f = resumir_farol(base, bairros, equivalencias)
            valores = {"_dia": f["total"]} if f["aplicavel"] else None
            parcial = f["cobertura_incerta"]
        else:
            r = resumir_pressao(base, bairros, equivalencias)
            valores = r["valores"] if not r["sem"] else None
            parcial = False
        if valores:
            ficha["detalhes"].update({CAMPOS[k]: v for k,v in valores.items()})
            meta[fonte] = instante
            totais["atualizadas"] += 1
        if not valores or parcial:
            meta[fonte+"_aviso"] = "Cobertura parcial" if valores else "Sem confirmação"
            totais["pendentes"] += 1
        else:
            meta.pop(fonte+"_aviso", None)
    return p, totais


def situacao(ficha, fonte, hoje):
    meta = ficha.get("integracao", {})
    if fonte in meta.get("proteger", []):
        return "🔒 Manual"
    if meta.get(fonte+"_aviso"):
        return "🟠 "+meta[fonte+"_aviso"]
    data = meta.get(fonte, "")
    if not data:
        return "⚪ Sem sincronização"
    return ("🟢 " if data.startswith(hoje+" ") else "🟠 ")+data


def sincronizar(fonte, pid=None):
    from auth import pode_executar_acao
    from ficha_operacional_backend import listar_projetos, abrir_projeto, gravar_projeto
    from ficha_operacional_integracoes import _permissao, _ler_pressao, _ler_farol
    from ficha_operacional_territorio import listar_equivalencias
    ler = _ler_farol if fonte=="farol" else _ler_pressao
    ler.clear()
    if not pode_executar_acao("4","editar"):
        return "Sem permissão para sincronizar as fichas.", True
    _permissao("3" if fonte=="farol" else "1")
    ativos = [x for x in listar_projetos() if str(x.get("sincronizar")).lower()=="true"
              and (pid is None or x["id"]==pid)]
    if not ativos:
        return "", False
    hoje = hoje_operacional()
    eq = listar_equivalencias()
    base = ler(hoje)
    if fonte=="pressao":
        base = base[0]
    instante = datetime.now(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y %H:%M:%S")
    totais = dict(atualizadas=0, pendentes=0, protegidas=0)
    falhas = 0
    for alvo in ativos:
        try:
            row = abrir_projeto(alvo["id"])
            if row["revisao"] != alvo["revisao"]:
                falhas += 1
                continue
            novo, contagem = aplicar(row["dados"], fonte, base, eq, instante)
            if novo.get("sincronizar") and novo != row["dados"]:
                gravar_projeto(novo, "editar", row)
            for nome in totais:
                totais[nome] += contagem[nome]
        except Exception:
            falhas += 1
    return (f"Ficha Operacional · {FONTES[fonte]} · {totais['atualizadas']} atualizadas · "
            f"{totais['pendentes']} a conferir · {totais['protegidas']} protegidas · "
            f"{falhas} projeto(s) com falha.", bool(falhas or totais["pendentes"]))


def executar(fonte, pid=None):
    import streamlit as st
    try:
        msg, pendente = sincronizar(fonte, pid)
    except Exception:
        msg, pendente = f"Ficha Operacional · {FONTES[fonte]} · Falha na sincronização. Tente novamente na ficha.", True
    chave = "fo_sync_pendente_"+fonte
    if pendente:
        st.session_state[chave] = msg
    elif pid is None:
        st.session_state.pop(chave, None)
    return msg, pendente
