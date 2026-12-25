"""Notificações da sessão. A central usa apenas o resumo dos pontos compartilhados."""
from datetime import datetime
from functools import lru_cache
from io import BytesIO
import logging
from time import time
from zoneinfo import ZoneInfo

import streamlit as st

import alertas_farol
from direcionamento_dados import (
    PENDENTE, bases, cruzar, dia_base, normalizar_municipio, preparar_mapa,
    sinais_compartilhados, nova_apos_resolucao,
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
    ativos, resolvidos, ultimos = set(), {}, {}
    for cidade, itens in registros.items():
        for item in itens:
            chave = cidade, item["Bairro"]
            if item["Status"] == "Concluído":
                resolvidos.setdefault(chave, []).append(item.get("Atualização"))
                if item.get("_base"):
                    ultimos[chave] = max(item,ultimos.get(chave,item),
                        key=lambda x:datetime.strptime(x["Atualização"],"%d/%m/%Y %H:%M:%S"))
            elif item["Status"] != PENDENTE:
                ativos.add(chave)

    recorrentes.intersection_update(atuais.keys() - ativos)
    for chave in list(pendentes):
        if chave not in atuais or chave in ativos:
            del pendentes[chave]
    for chave in sorted(atuais.keys() - ativos):
        nova = chave not in anteriores
        if chave in ultimos:
            _, total, baixas = atuais[chave]
            if not nova_apos_resolucao(ultimos[chave],hoje,total,baixas):
                recorrentes.discard(chave)
                pendentes.pop(chave,None)
                continue
            nova = chave not in recorrentes
            recorrentes.add(chave)
        elif chave in resolvidos:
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
    z-index:990; align-items:flex-end; pointer-events:none; gap:.45rem !important;
}
.st-key-pd_central button, .st-key-pd_pilha, .st-key-m3_pilha {pointer-events:auto}
.st-key-pd_central [data-testid="stPopover"] {display:flex; justify-content:flex-end}
.st-key-pd_central [data-testid="stPopover"] button {
    border-radius:2rem; box-shadow:0 3px 12px #0002;
}
:is(.st-key-m10_aviso,.st-key-m10_aviso_pessoal,.st-key-m10_aviso_novo) [data-testid="stButton"] {display:flex;justify-content:flex-end}
:is(.st-key-m10_aviso,.st-key-m10_aviso_pessoal,.st-key-m10_aviso_novo) button {
    background:#fff1b5 !important;color:#493509 !important;border:1px solid #e9c962 !important;
    border-radius:1.4rem;box-shadow:0 3px 10px #0002;font-weight:650;
}
:is(.st-key-m10_aviso_pessoal,.st-key-m10_aviso_novo) button {
    background:#be1c2d !important;color:#fff !important;border-color:#9f1423 !important;
}
:is(.st-key-m10_aviso_pessoal,.st-key-m10_aviso_novo) button:hover {background:#991b27 !important}
:is(.st-key-m10_aviso_pessoal,.st-key-m10_aviso_novo) button * {color:#fff !important}
.st-key-m10_aviso button:hover {background:#ffe58a !important}
.st-key-central_limpar_alertas button {
    min-height:1.65rem; padding:.125rem .4rem; border:none !important;
    box-shadow:none !important; background:transparent !important;
}
.st-key-central_limpar_alertas button p {font-size:.8rem; font-weight:500}
.st-key-central_limpar_alertas button:enabled:hover p {text-decoration:underline}
.st-key-pd_pilha {
    width:min(18rem,88vw) !important; max-height:45vh; overflow:auto; gap:.35rem !important;
}
.st-key-pd_pilha button {
    text-align:left; justify-content:flex-start; padding:.6rem .95rem;
    background:#fff1b5 !important; border:1px solid #e9c962 !important;
    color:#44320a !important; border-radius:.75rem; box-shadow:0 3px 10px #0002;
}
.st-key-pd_pilha button p {color:#44320a !important; font-weight:700}
.st-key-pd_pilha button:hover {background:#ffe58a !important}
    @keyframes m10_pulsar {
        0%,100% {box-shadow:0 0 0 0 #ef233c00;filter:brightness(.86)}
        50% {box-shadow:0 0 0 6px #ef233c50;filter:brightness(1.14)}
    }
    @media (prefers-reduced-motion: no-preference) {
        .st-key-m10_aviso_novo button {animation:m10_pulsar 1.8s ease-in-out infinite}
    }
@keyframes pd_aviso {from {opacity:0;transform:translateX(30px)} 5%,95% {opacity:1;transform:none}
    to {opacity:0;visibility:hidden;transform:translateX(10px)}}
@keyframes pd_ocultar {to {visibility:hidden;pointer-events:none}}
</style>
"""


INTERVALO_ALERTAS = 30 * 60


@lru_cache(maxsize=2)
def _icone_guia(com_alerta):
    """Gota do PRISMA em PNG, com indicador legível na escala da guia."""
    from PIL import Image, ImageDraw

    imagem = Image.new("RGBA", (128, 128))
    desenho = ImageDraw.Draw(imagem)
    azul = "#1587db"
    desenho.polygon([(56, 4), (96, 58), (16, 58)], fill=azul)
    desenho.ellipse((10, 33, 102, 125), fill=azul)
    desenho.arc((24, 47, 88, 111), 100, 173, fill="#96e6ff", width=9)
    if com_alerta:
        desenho.ellipse((65, 0, 127, 62), fill="#ef233c", outline="white", width=6)
    saida = BytesIO()
    imagem.resize((64, 64), Image.Resampling.LANCZOS).save(saida, format="PNG")
    return saida.getvalue()


def _titulo_guia(total):
    return f"({total}) PRISMA COI" if total else "PRISMA COI"


def _atualizar_guia(total):
    st.set_page_config(page_title=_titulo_guia(total), page_icon=_icone_guia(total > 0))


@st.fragment(run_every=1.3)
def _piscar_guia():
    # A central decide quando montar este fragmento. Nenhuma consulta por ciclo.
    sinal = st.session_state.get("m10_sinal_guia")
    if not sinal or sinal["usuario"] != st.session_state.get("prisma_usuario_id"):
        return
    sinal["aviso"] = not sinal["aviso"]
    titulo = "🔴 Pendência para visualizar" if sinal["aviso"] else _titulo_guia(sinal["total"])
    st.set_page_config(page_title=titulo, page_icon=_icone_guia(sinal["aviso"] or sinal["total"] > 0))


def limpar_alertas(fila_farol, pendentes):
    """Dispensa os avisos da sessão, preservando os controles de recorrência."""
    fila_farol.clear()
    pendentes.clear()


@st.fragment(run_every=15)
def central():
    from auth import verificar_autenticacao, tem_acesso_modulo
    st.session_state.pop("m10_sinal_guia", None)
    if not verificar_autenticacao():
        return
    pode_abrir = tem_acesso_modulo("9")
    estado = st.session_state.setdefault("pd_alertas", {})
    agora = time()
    try:
        compartilhado = sinais_compartilhados()
    except Exception:
        logging.exception("Resumo de direcionamentos indisponível")
        registros = None
    else:
        geracao = compartilhado["geracao"]
        if st.session_state.get("pd_geracao",geracao) != geracao:
            estado.clear()
        st.session_state["pd_geracao"] = geracao
        registros = compartilhado["sinais"]
    if registros is None:
        estado["falha_sinais"] = True
    else:
        estado.pop("falha_sinais",None)
    if registros is not None and agora >= estado.get("proxima_consulta", 0):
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
    elif registros is not None and "anteriores" in estado:
        # Baixar pendências locais sem consultar novamente os módulos 1 e 3.
        atualizar(estado, estado["anteriores"], registros, estado["dia"], agora)
    falha = estado.get("falha", False) or estado.get("falha_sinais",False)

    fila_farol, falha_farol = {}, False
    if tem_acesso_modulo("3"):
        fila_farol, falha_farol = alertas_farol.receber(agora)
    else:
        st.session_state.pop("m3_avisos", None)
    pendentes = estado.get("pendentes", {})
    agora = time()
    recentes = [k for k in reversed(pendentes) if agora - pendentes[k] < 10]
    novos_farol = [a for a in reversed(fila_farol.values()) if agora - a["recebido"] < 10]
    total = len(pendentes) + len(fila_farol)
    piscar = False
    st.html(_ESTILO)
    with st.container(key="pd_central"):
        with st.popover(f"🔔 {total}", help="Central de notificações"):
            if falha_farol:
                st.caption("Alertas do Farol temporariamente indisponíveis.")
            if falha:
                st.caption("Atualização indisponível. Nova tentativa automática.")
            if not total:
                st.caption("Nenhum alerta pendente.")
            else:
                with st.container(height=min(340, 70 * total + 20), border=False):
                    for aviso in reversed(fila_farol.values()):
                        alertas_farol.botao(aviso, fila_farol, "m3_sino_")
                    for cidade, bairro in reversed(pendentes):
                        if st.button(f"⚠️ Bairro {bairro} · {cidade}", key=f"pd_sino_{cidade}_{bairro}", width="stretch"):
                            if pode_abrir:
                                abrir((cidade, bairro), pendentes)
                            else:
                                pendentes.pop((cidade, bairro), None)
                                st.rerun(scope="fragment")
            with st.container(horizontal=True, horizontal_alignment="right", gap=None):
                st.button("Limpar", key="central_limpar_alertas", type="tertiary", width="content",
                          disabled=not total, on_click=limpar_alertas, args=(fila_farol, pendentes))
        if tem_acesso_modulo("10"):
            from pendencias import aviso_no_sino
            piscar = aviso_no_sino() is True
        if piscar:
            st.session_state["m10_sinal_guia"] = {
                "usuario": st.session_state.get("prisma_usuario_id"), "total": total, "aviso": False,
            }
            _piscar_guia()
        else:
            _atualizar_guia(total)
        if novos_farol:
            idade = max(0, agora - novos_farol[0]["recebido"])
            st.html(f"""<style>
                .st-key-m3_pilha {{width:min(18rem,88vw) !important;max-height:45vh;overflow:auto;
                    gap:.35rem !important;animation:pd_ocultar 0s {10-idade:.3f}s forwards}}
                .st-key-m3_pilha button {{background:#d8edff !important;color:#10395e !important;
                    border:1px solid #8ec1ed !important;box-shadow:0 3px 10px #0002;border-radius:.75rem;
                    padding:.6rem .95rem;justify-content:flex-start;animation:pd_aviso 10s ease -{idade:.3f}s forwards}}
                .st-key-m3_pilha button p {{color:#10395e !important;font-weight:700}}
                .st-key-m3_pilha button:hover {{background:#beddff !important}}
                @media(prefers-reduced-motion:reduce){{.st-key-m3_pilha button {{animation:none}}}}
                </style>""")
            with st.container(key="m3_pilha"):
                for aviso in novos_farol:
                    alertas_farol.botao(aviso, fila_farol, "m3_popup_")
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
