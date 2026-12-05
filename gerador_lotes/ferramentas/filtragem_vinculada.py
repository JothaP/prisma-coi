"""Filtragem vinculada a Evento: mesma seleção de O.S. do cruzamento de Eventos.

Não redefine territorialidade ou janela: recebe chaves (matrícula, protocolo)
que foram aprovadas pela ferramenta Eventos e localiza essas linhas na
mesma base carregada no Hub.
"""
from datetime import datetime

import pandas as pd
import streamlit as st

from ..estado import limpar_resultado, obter_base
from ..exportacao import dataframe_para_excel
from .eventos import REGRAS_JANELA, filtrar_os_por_chaves


def limpar_vinculo_evento():
    """Encerra somente a consulta vinculada, sem apagar bases no Hub."""
    st.session_state.pop("filtragem_evento_vinculado", None)
    for chave in (
        "filtragem_vinculo_observacao",
        "df_resultado_lote", "df_log", "nome_arquivo_resultado",
        "df_resultado", "df_comparacao_eventos",
    ):
        st.session_state.pop(chave, None)
    limpar_resultado()


def render_filtragem_vinculada(modo, df_base, vinculo, gerar_lote_cancelamento):
    """Consulta auditável, com trava antes do cancelamento."""
    st.subheader("🔗 Filtragem vinculada ao evento")
    st.info(
        "Consulta recebida de Eventos. A seleção abaixo contém somente as "
        "O.S. vinculadas pelo cruzamento original, preservando as janelas "
        "de horário e os bairros, sem reconstruir filtros manuais."
    )

    col1, col2 = st.columns(2)
    with col1:
        if st.button(
            "⬅️ Voltar aos Eventos",
            key="filtragem_vinculada_voltar_eventos",
            use_container_width=True,
        ):
            limpar_vinculo_evento()
            st.session_state["ferramenta_atual"] = "eventos"
            st.rerun()
    with col2:
        if st.button(
            "🔎 Usar Filtragem manual",
            key="filtragem_vinculada_ir_manual",
            use_container_width=True,
        ):
            limpar_vinculo_evento()
            st.rerun()

    st.markdown(f'**Município:** {vinculo["cidade"]}')
    st.markdown(f'**Bairros relacionados:** {vinculo["bairros"]}')
    st.markdown(f'**Evento/Ativo:** {vinculo["observacao"] or "Não informado"}')
    st.markdown(
        "**Período do evento:** "
        + vinculo["inicio"].strftime("%d/%m/%Y %H:%M")
        + " até "
        + vinculo["fim"].strftime("%d/%m/%Y %H:%M")
    )
    st.caption(
        "Janela aplicada por Eventos: "
        + REGRAS_JANELA.get(
            vinculo["regra_janela"], vinculo["regra_janela"]
        )
        + ". As O.S. foram selecionadas pelas mesmas chaves de "
        "matrícula e protocolo usadas em Eventos."
    )

    assinaturas = st.session_state.get("assinaturas_upload", {})
    assinatura_atual = assinaturas.get(vinculo["modo"].lower())
    if (
        modo != vinculo["modo"]
        or assinatura_atual != vinculo["assinatura_base"]
        or id(df_base) != vinculo["id_base"]
        or assinaturas.get("eventos") != vinculo["assinatura_eventos"]
        or id(obter_base("eventos")) != vinculo["id_eventos"]
    ):
        st.error(
            "A base ou o modo API/THE mudou desde a análise de Eventos. "
            "Volte aos Eventos e execute a análise novamente. "
            "O lote não será gerado com bases diferentes."
        )
        return

    try:
        df_filtrado, chaves_ausentes, linhas_repetidas = (
            filtrar_os_por_chaves(df_base, vinculo["chaves_os"])
        )
    except ValueError as erro:
        st.error(f"Falha na seleção vinculada: {erro}")
        return

    quantidade_evento = int(vinculo["quantidade"])
    quantidade_filtragem = len(df_filtrado)
    diferenca = quantidade_filtragem - quantidade_evento
    k1, k2, k3 = st.columns(3)
    k1.metric("O.S. indicadas por Eventos", quantidade_evento)
    k2.metric("O.S. encontradas na Filtragem", quantidade_filtragem)
    k3.metric("Diferença", diferenca)

    if linhas_repetidas:
        st.info(
            f"{linhas_repetidas} registro(s) repetido(s) da mesma matrícula/"
            "protocolo foram consolidados. Cada O.S. aparece uma única vez."
        )
    if chaves_ausentes or diferenca:
        st.error(
            "A lista de Eventos não foi reproduzida integralmente. "
            "O lote está bloqueado para evitar cancelamentos incorretos."
        )
        if chaves_ausentes:
            st.dataframe(
                pd.DataFrame([
                    {"Matrícula": item[0], "Protocolo": item[1]}
                    for item in sorted(chaves_ausentes)
                ]),
                use_container_width=True,
                hide_index=True,
            )
        return

    if df_filtrado.empty:
        st.warning("Nenhuma O.S. foi vinculada a este evento.")
        return

    st.success(
        "Conferência concluída: as O.S. únicas de Eventos foram "
        "localizadas na mesma base de Filtragem."
    )
    st.markdown("### 📋 Ordens de serviço relacionadas")
    st.dataframe(df_filtrado, use_container_width=True, height=420)
    previa = dataframe_para_excel(df_filtrado, nome_aba="Filtragem Vinculada")
    if previa:
        st.download_button(
            "⬇️ Baixar prévia das O.S.",
            data=previa,
            file_name=f"Previa_Evento_{modo}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="filtragem_vinculada_download_previa",
            use_container_width=True,
        )

    st.divider()
    st.markdown("### 📦 Geração do lote de cancelamento")
    observacao = st.text_input(
        "Observação do lote",
        key="filtragem_vinculo_observacao",
        help="Texto a constar em todas as O.S. incluídas neste lote.",
    )
    if st.button(
        "📦 Gerar lote deste evento",
        type="primary",
        key="filtragem_vinculada_gerar_lote",
        use_container_width=True,
    ):
        try:
            lote, log = gerar_lote_cancelamento(
                df_filtrado, modo, observacao=observacao,
            )
        except ValueError as erro:
            st.error(f"Falha ao gerar o lote: {erro}")
            return
        st.session_state["df_resultado_lote"] = lote
        st.session_state["df_log"] = log
        st.session_state["nome_arquivo_resultado"] = (
            f"Lote_Evento_{modo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        )
        st.rerun()

    lote = st.session_state.get("df_resultado_lote")
    log = st.session_state.get("df_log")
    if lote is None:
        return

    st.metric("O.S. válidas no lote", len(lote))
    if len(lote) != quantidade_evento:
        st.warning(
            "Algumas O.S. identificadas em Eventos não puderam entrar no "
            "lote. Consulte o LOG para identificar protocolos inválidos ou "
            "cidades sem zona cadastrada."
        )
    if not lote.empty:
        st.dataframe(lote, use_container_width=True, hide_index=True)
        arquivo_lote = dataframe_para_excel(lote, nome_aba="Lote")
        if arquivo_lote:
            st.download_button(
                "⬇️ Baixar lote de cancelamento",
                data=arquivo_lote,
                file_name=st.session_state.get(
                    "nome_arquivo_resultado", f"Lote_Evento_{modo}.xlsx"
                ),
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="filtragem_vinculada_download_lote",
                type="primary",
                use_container_width=True,
            )
    else:
        st.warning("Nenhuma O.S. válida foi gerada para o lote.")

    st.markdown("### 📝 LOG")
    if log is not None and not log.empty:
        st.warning(f"{len(log)} O.S. não incluída(s) no lote.")
        st.dataframe(log, use_container_width=True, hide_index=True)
        arquivo_log = dataframe_para_excel(log, nome_aba="LOG")
        if arquivo_log:
            st.download_button(
                "⬇️ Baixar LOG",
                data=arquivo_log,
                file_name=f"LOG_Evento_{modo}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="filtragem_vinculada_download_log",
                use_container_width=True,
            )
    else:
        st.success("Nenhuma inconsistência na geração do lote.")
