"""Notificações da sessão. Apenas os sinais territoriais são compartilhados."""
from datetime import datetime
import logging
from time import time
from zoneinfo import ZoneInfo

import streamlit as st

from direcionamento_dados import (
    PENDENTE, bases, cruzar, dia_base, normalizar_municipio, preparar_mapa,
)
from farol_eventos_relatorio_integrado import bairros_do_farol


@st.cache_data(max_entries=3, ttl=60, show_spinner=False)
def sinais(hoje, versao, _pedidos, _medidas):
    def cidades(base, coluna, data):
        return set(base.loc[base[data].map(dia_base) == hoje, coluna].map(normalizar_municipio))

    candidatas = cidades(_pedidos, "Cidade", "Dt. Emissão") & cidades(_medidas, "Municipio", "Data")
    feicoes = bairros_do_farol()
    if not feicoes:
        raise ValueError("Camada de bairros indisponível")
    resultado = {}
    for cidade in candidatas & {f.get("municipio") for f in feicoes}:
        nomes = sorted({l["bairro"] for l in preparar_mapa(feicoes, cidade)})
        resumo, _ = cruzar(_pedidos, _medidas, feicoes, cidade, nomes, hoje, hoje, versao)
        for bairro, r in resumo.items():
            if r["os"] and r["baixas"]:
                resultado[cidade, bairro] = (r["protocolos"], r["os"], r["baixas"])
    return resultado


def atualizar(estado, atuais, registros, hoje, agora):
    """Primeira leitura silenciosa. Só uma nova ocorrência reabre um resolvido."""
    primeira = "dia" not in estado
    if estado.get("dia") != hoje:
        estado.clear()
        estado.update(dia=hoje, anteriores={}, pendentes={}, recorrentes=set(), fechados={})
    anteriores = estado["anteriores"]
    pendentes = estado["pendentes"]
    recorrentes = estado["recorrentes"]
    fechados = estado["fechados"]
    ativos, resolvidos = set(), {}
    for cidade, itens in registros.items():
        for item in itens:
            chave = cidade, item["Bairro"]
            if item["Status"] == "Concluído":
                resolvidos.setdefault(chave, []).append(item.get("Atualização"))
            elif item["Status"] != PENDENTE:
                ativos.add(chave)

    recorrentes.intersection_update(atuais.keys() - ativos)
    for chave in list(pendentes):
        if chave not in atuais or chave in ativos:
            del pendentes[chave]
    for chave in sorted(atuais.keys() - ativos):
        nova = chave not in anteriores
        if chave in resolvidos:
            if fechados.get(chave) != resolvidos[chave] and chave in anteriores:
                pendentes.pop(chave, None)
                recorrentes.discard(chave)
                continue
            if not nova:
                os, total, baixas = atuais[chave]
                antigas, qtd, medicoes = anteriores[chave]
                nova = chave not in recorrentes and bool(os - antigas or total > qtd or baixas > medicoes)
            if nova and not primeira:
                recorrentes.add(chave)
        if nova and not primeira:
            pendentes[chave] = agora
    estado.update(anteriores=atuais, fechados=resolvidos)


def abrir(chave, pendentes):
    from auth import tem_acesso_modulo
    if not tem_acesso_modulo("9"):
        return
    pendentes.pop(chave, None)
    st.session_state["pd_destino_alerta"] = chave
    st.switch_page("pages/9_Painel_de_Direcionamento.py")


_ESTILO = """
<style>
.st-key-pd_central {
    position:fixed !important; top:3.8rem; right:1rem; width:auto !important;
    z-index:990; align-items:flex-end; gap:.45rem !important;
}
.st-key-pd_central [data-testid="stPopover"] {display:flex; justify-content:flex-end}
.st-key-pd_central [data-testid="stPopover"] button {
    border-radius:2rem; box-shadow:0 3px 12px #0002;
}
.st-key-lab10_aviso [data-testid="stButton"] {display:flex;justify-content:flex-end}
.st-key-lab10_aviso button {
    background:#fff1b5 !important;color:#493509 !important;border:1px solid #e9c962 !important;
    border-radius:1.4rem;box-shadow:0 3px 10px #0002;font-weight:650;
}
.st-key-lab10_aviso button:hover {background:#ffe58a !important}
.st-key-pd_pilha {
    width:min(18rem,88vw) !important; max-height:65vh; overflow:auto; gap:.35rem !important;
}
.st-key-pd_pilha button {
    text-align:left; justify-content:flex-start; padding:.6rem .95rem;
    background:#fff1b5 !important; border:1px solid #e9c962 !important;
    color:#44320a !important; border-radius:.75rem; box-shadow:0 3px 10px #0002;
}
.st-key-pd_pilha button p {color:#44320a !important; font-weight:700}
.st-key-pd_pilha button:hover {background:#ffe58a !important}
@keyframes pd_aviso {from {opacity:0;transform:translateX(30px)} 5%,95% {opacity:1;transform:none}
    to {opacity:0;visibility:hidden;transform:translateX(10px)}}
@keyframes pd_ocultar {to {visibility:hidden;pointer-events:none}}
</style>
"""


INTERVALO_ALERTAS = 30 * 60


# O pulso leve preserva o prazo entre trocas de página e cliques no sino.
@st.fragment(run_every=60)
def central():
    from auth import verificar_autenticacao, tem_acesso_modulo
    if not verificar_autenticacao():
        return
    pode_abrir = tem_acesso_modulo("9")
    usuario = str(st.session_state.get("prisma_usuario_id") or st.session_state.get("usuario_logado", ""))
    estado = st.session_state.setdefault("pd_alertas", {})
    agora = time()
    registros = {m: itens for (u, m), itens in st.session_state.get("pd_comunicados", {}).items()
                 if u == usuario}
    if agora >= estado.get("proxima_consulta", 0):
        try:
            pedidos, medidas, _, versao = bases()
            hoje = datetime.now(ZoneInfo("America/Fortaleza")).date()
            atuais = sinais(hoje, versao, pedidos, medidas)
            estado["falha"] = False
        except Exception:
            logging.exception("Consulta dos alertas do Painel de Direcionamento indisponível")
            estado["falha"] = True
        else:
            atualizar(estado, atuais, registros, hoje, time())
        estado["proxima_consulta"] = agora + INTERVALO_ALERTAS
    elif "anteriores" in estado:
        # Baixar pendências locais sem consultar novamente os módulos 1 e 3.
        atualizar(estado, estado["anteriores"], registros, estado["dia"], agora)
    falha = estado.get("falha", False)

    pendentes = estado.get("pendentes", {})
    agora = time()
    recentes = [k for k in reversed(pendentes) if agora - pendentes[k] < 10]
    st.html(_ESTILO)
    with st.container(key="pd_central"):
        with st.popover(f"🔔 {len(pendentes)}", help="Alertas do Painel de Direcionamento"):
            if falha:
                st.caption("Atualização indisponível. Nova tentativa automática.")
            if not pendentes:
                st.caption("Nenhum alerta pendente.")
            else:
                with st.container(height=min(340, 70 * len(pendentes) + 20), border=False):
                    for cidade, bairro in reversed(pendentes):
                        if st.button(f"⚠️ Bairro {bairro} · {cidade}", key=f"pd_sino_{cidade}_{bairro}", width="stretch"):
                            if pode_abrir:
                                abrir((cidade, bairro), pendentes)
                            else:
                                pendentes.pop((cidade, bairro), None)
                                st.rerun(scope="fragment")
        if tem_acesso_modulo("teste"):
            from pendencias_teste import aviso_no_sino
            aviso_no_sino()
        if recentes:
            idade = max(0, agora - pendentes[recentes[0]])
            st.html(f"""<style>
                .st-key-pd_pilha {{animation:pd_ocultar 0s {10-idade:.3f}s forwards}}
                .st-key-pd_pilha button {{animation:pd_aviso 10s ease -{idade:.3f}s forwards}}
                @media(prefers-reduced-motion:reduce){{.st-key-pd_pilha button {{animation:none}}}}
                </style>""")
            with st.container(key="pd_pilha"):
                for cidade, bairro in recentes:
                    if st.button(f"⚠️ Bairro {bairro}", key=f"pd_popup_{cidade}_{bairro}", width="stretch"):
                        if pode_abrir:
                            abrir((cidade, bairro), pendentes)
                        else:
                            pendentes.pop((cidade, bairro), None)
                            st.rerun(scope="fragment")
