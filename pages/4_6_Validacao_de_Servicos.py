"""PRISMA-COI | Módulo 4.6 — Validação de Serviços.

Analisa uma planilha de acompanhamento e uma ou mais bases de O.S.,
sem alterar dados originais, e gera lote XLSX somente com divergências.
"""
from datetime import datetime
from html import escape as html_escape

import streamlit as st

from auth import exigir_acesso_modulo, verificar_autenticacao
from validacao_servicos_core import gerar_lote_xlsx, validar_servicos
from validacao_servicos_indicadores import resumir_servicos
from validacao_servicos_leitura import (
    ErroValidacaoServicos,
    preparar_bases_os,
    preparar_planilha_servicos,
)


st.set_page_config(
    page_title="Validação de Serviços | PRISMA-COI",
    page_icon="✅",
    layout="wide",
    initial_sidebar_state="expanded",
)

exigir_acesso_modulo("4")
if not verificar_autenticacao():
    st.warning("Sessão não iniciada ou expirada.")
    if st.button("Ir para o Login", key="vs_ir_login"):
        st.switch_page("app.py")
    st.stop()


@st.cache_data(show_spinner=False, max_entries=5)
def _carregar_servicos(nome_servicos, conteudo_servicos):
    """Lê a planilha de serviços sem depender das bases operacionais."""
    return preparar_planilha_servicos(nome_servicos, conteudo_servicos)


@st.cache_data(show_spinner=False, max_entries=5)
def _resumir_planilha(nome_servicos, conteudo_servicos):
    """Disponibiliza KPIs e códigos únicos logo após carregar os serviços."""
    return resumir_servicos(_carregar_servicos(nome_servicos, conteudo_servicos))


@st.cache_data(show_spinner=False, max_entries=5)
def _validar_lote(nome_servicos, conteudo_servicos, arquivos_bases):
    acompanhamento = _carregar_servicos(nome_servicos, conteudo_servicos)
    operacionais = preparar_bases_os(arquivos_bases)
    return validar_servicos(acompanhamento, operacionais)


@st.cache_data(show_spinner=False, max_entries=5)
def _excel_lote(resultado):
    return gerar_lote_xlsx(resultado)


with st.sidebar:
    st.markdown("### ✅ Validação de Serviços")
    st.caption("Módulo 4 · Ferramentas Operacionais")
    st.divider()
    if st.button(
        "⬅️ Voltar às Ferramentas Operacionais",
        use_container_width=True, key="vs_voltar_ferramentas",
    ):
        st.switch_page("pages/4_Ferramentas_Operacionais.py")
    if st.button(
        "🏠 Menu Principal", use_container_width=True,
        key="vs_voltar_menu",
    ):
        st.switch_page("app.py")
    st.divider()
    st.caption(
        "Processamento temporário nesta sessão. Nenhuma O.S. ou planilha "
        "de origem é editada."
    )

st.title("✅ Validação de Serviços")
st.caption(
    "Ferramentas Operacionais · Módulo 4.6 · "
    "Desdobramentos e alterações de ordens de serviço"
)
st.markdown(
    "Compare a situação registrada na **planilha de serviços** com uma "
    "ou mais **bases de O.S.** para gerar apenas os apontamentos que "
    "necessitam acompanhamento."
)

st.subheader("1. Planilha de serviços")
arquivo_servicos = st.file_uploader(
    "Carregar planilha de acompanhamento",
    type=["xlsx", "csv"],
    accept_multiple_files=False,
    key="vs_arquivo_acompanhamento",
    help=(
        "A planilha deve conter Matrícula, Número da OS, Serviço, "
        "Código e Status."
    ),
)

if arquivo_servicos is None:
    st.info(
        "Envie a planilha de serviços para visualizar os KPIs e os códigos "
        "únicos antes de buscar as bases de O.S."
    )
    st.stop()

try:
    with st.spinner("Lendo a planilha de serviços e preparando indicadores..."):
        indicadores_servicos = _resumir_planilha(
            arquivo_servicos.name, arquivo_servicos.getvalue()
        )
except (ErroValidacaoServicos, ValueError) as erro:
    st.error(f"Não foi possível analisar a planilha de serviços: {erro}")
    st.stop()
except Exception:
    st.error(
        "Falha inesperada na leitura da planilha de serviços. "
        "Confira as colunas e o formato do arquivo."
    )
    st.stop()

st.divider()
st.subheader("Panorama da planilha de serviços")

# Grade compacta: quatro cartões sempre na mesma linha no desktop.
# Valores longos quebram dentro da caixa, aumentando somente a altura.
st.markdown(
    """
    <style>
    .vs-kpis-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 10px;
        align-items: stretch;
        width: 100%;
        margin: 4px 0 14px;
    }
    .vs-kpi {
        min-width: 0;
        box-sizing: border-box;
        padding: 12px 12px 14px;
        min-height: 126px;
        border: 1px solid #365777;
        border-top: 3px solid #51c6bf;
        border-radius: 12px;
        background: linear-gradient(145deg, #183655 0%, #10243d 100%);
        color: #f7faff !important;
        display: flex;
        flex-direction: column;
        gap: 6px;
    }
    .vs-kpi-label {
        font-size: 11px;
        font-weight: 650;
        line-height: 1.35;
        color: #cddff3 !important;
        opacity: 1;
        white-space: normal;
        overflow-wrap: anywhere;
    }
    .vs-kpi-value {
        font-size: clamp(16px, 1.65vw, 23px);
        font-weight: 750;
        color: #ffffff !important;
        line-height: 1.25;
        overflow-wrap: anywhere;
        word-break: normal;
    }
    .vs-kpi-detail {
        font-size: 11px;
        line-height: 1.4;
        color: #c5d9ed !important;
        opacity: 1;
        overflow-wrap: anywhere;
        margin-top: auto;
    }
    @media (max-width: 640px) {
        .vs-kpis-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _caixa_kpi(titulo, valor, detalhe=""):
    return (
        '<div class="vs-kpi">'
        f'<div class="vs-kpi-label">{html_escape(str(titulo))}</div>'
        f'<div class="vs-kpi-value">{html_escape(str(valor))}</div>'
        f'<div class="vs-kpi-detail">{html_escape(str(detalhe))}</div>'
        '</div>'
    )


servico_critico = indicadores_servicos["servico_critico"]
prazo_critico = indicadores_servicos["maior_prazo_excedido"]
st.markdown(
    '<div class="vs-kpis-grid">'
    + _caixa_kpi("Total de Serviços", indicadores_servicos["total_servicos"])
    + _caixa_kpi(
        "Serviço Crítico",
        servico_critico["descricao"],
        f'{servico_critico["quantidade"]:,} registro(s)'.replace(",", "."),
    )
    + _caixa_kpi(
        "Maior Prazo Excedido",
        f'{prazo_critico["dias"]} dias' if prazo_critico else "—",
        f'O.S. {prazo_critico["os"]}'
        if prazo_critico else "Sem prazo excedido identificado.",
    )
    + _caixa_kpi(
        "Tipos de Desdobramento",
        indicadores_servicos["tipos_desdobramento"],
    )
    + '</div>',
    unsafe_allow_html=True,
)

codigos_unicos = indicadores_servicos["codigos_unicos"]
st.markdown("**Códigos de serviços únicos:**")
if codigos_unicos:
    st.code(",".join(codigos_unicos), language=None)
    st.caption(
        "Copie a relação de códigos para filtrar e exportar as bases "
        "de O.S. de serviços antes de realizar o cruzamento."
    )
else:
    st.caption("Nenhum código de serviço informado na planilha.")
st.caption(
    "KPIs calculados sobre a planilha de serviços, não sobre o lote. "
    "O atraso utiliza 'Dias restantes' (valor negativo = dias excedidos); "
    "se necessário, usa 'Dias em aberto' menos 'Prazo (dias)' quando disponíveis."
)

st.divider()
st.subheader("2. Bases de O.S. de serviços")
st.caption(
    "Use os códigos únicos acima para localizar e exportar as bases "
    "necessárias. Só então carregue os arquivos para validar as O.S."
)
arquivos_os = st.file_uploader(
    "Carregar uma ou mais bases de O.S.",
    type=["xlsx", "csv"],
    accept_multiple_files=True,
    key="vs_arquivos_operacionais",
    help=(
        "Aceita uma ou mais bases, inclusive relatórios não agendados "
        "exportados em XLSX. Compara número da O.S., matrícula, "
        "status e código/descrição."
    ),
)

st.caption(
    "**Critérios:** Backlog = Pendente; mudança de status ou dígito "
    "de trâmite; dígito gerador do código do serviço; O.S. incompleta; "
    "número de O.S. ou descrição divergente. "
    "A maior tramitação encontrada para o mesmo número-base e ano é "
    "considerada a versão atual entre os arquivos enviados."
)

with st.expander("Entenda o tratamento das correspondências", expanded=False):
    st.markdown(
        "- **O.S. completa:** mesma matrícula, número-base e ano; "
        "compara-se o maior dígito de trâmite encontrado e o status.\n"
        "- **O.S. sem ano ou dígito:** entra obrigatoriamente no lote "
        "para correção, mesmo que o serviço continue pendente.\n"
        "- **Dígito gerador do serviço:** compara códigos de seis dígitos "
        "na mesma matrícula; 121001, 221001 e 321001 representam "
        "o mesmo serviço lógico, mas com geradores diferentes. "
        "A observação será 'O.S com dígito gerador diferente'.\n"
        "- **Outra O.S. na mesma matrícula:** sinaliza divergência "
        "de identificação e de serviço quando identificada.\n"
        "- **Mais de uma possibilidade:** sinaliza dúvida, sem "
        "atribuir uma nova O.S. arbitrariamente.\n"
        "- **Não localizada:** requer consulta a outras bases; "
        "não significa automaticamente execução ou encerramento."
    )

if not arquivos_os:
    st.info(
        "Panorama pronto. Utilize os códigos acima para obter as bases "
        "de O.S. de serviços; depois carregue uma ou mais bases no campo "
        "abaixo para gerar o lote de acompanhamento."
    )
    st.stop()

try:
    with st.spinner("Cruzando O.S., matrículas, tramitações e status..."):
        resultado = _validar_lote(
            arquivo_servicos.name,
            arquivo_servicos.getvalue(),
            tuple((arq.name, arq.getvalue()) for arq in arquivos_os),
        )
except (ErroValidacaoServicos, ValueError) as erro:
    st.error(f"Não foi possível analisar as bases de O.S.: {erro}")
    st.stop()
except Exception:
    st.error(
        "Falha inesperada na comparação. Confira se as bases "
        "contêm as colunas obrigatórias e tente novamente."
    )
    st.stop()

lote = resultado["lote"]
sem_alteracao = resultado["sem_alteracao"]
contagens = resultado["contagens"]

st.divider()
st.subheader("Resultado do cruzamento")
a, b, c, d = st.columns(4)
a.metric("Registros na planilha", resultado["total_original"])
b.metric("O.S. sem apontamento", len(sem_alteracao))
c.metric("Lote de acompanhamento", len(lote))
d.metric("Registros nas bases", resultado["total_bases"])

if resultado["registros_duplicados"]:
    st.info(
        f"{resultado['registros_duplicados']} registro(s) idêntico(s) "
        "duplicado(s) na planilha de serviços foram consolidados, "
        "para não repetir O.S. no lote."
    )

with st.expander("Indicadores dos motivos de acompanhamento", expanded=True):
    indicadores = [
        ("Número da O.S. incompleto", "os_incompleta"),
        ("Mudança no dígito de trâmite", "retramitacao"),
        ("Dígito gerador diferente", "digito_gerador"),
        ("Mudança de status", "status_alterado"),
        ("Divergências de identificação/serviço", "divergencia"),
        ("O.S. não localizada", "nao_localizada"),
        ("Correspondências a verificar", "verificacao"),
    ]
    for rotulo, chave in indicadores:
        st.write(f"**{rotulo}:** {contagens.get(chave, 0)}")
    st.caption(
        "Uma O.S. pode ter mais de um apontamento. Por isso, a soma "
        "dos motivos pode ser maior que o total de linhas do lote."
    )

aba_lote, aba_ok = st.tabs(["📋 Lote de acompanhamento", "✅ Sem alterações"])
with aba_lote:
    st.caption(
        "O lote usa exatamente quatro campos: Matrícula, N. O.S, "
        "Descrição do Serviço e Observação. O número da O.S. é preservado "
        "tal como consta na planilha de serviços."
    )
    if lote.empty:
        st.success("Nenhuma O.S. precisa de acompanhamento com as bases informadas.")
    else:
        st.dataframe(lote, width="stretch", hide_index=True, height=430)
    st.download_button(
        "📥 Baixar lote de acompanhamento (XLSX)",
        data=_excel_lote(lote),
        file_name=(
            "validacao_servicos_lote_"
            + datetime.now().strftime("%Y%m%d_%H%M")
            + ".xlsx"
        ),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        use_container_width=True,
        type="primary",
        key="vs_baixar_lote",
    )

with aba_ok:
    if sem_alteracao.empty:
        st.info("Não há registros classificados como inalterados neste cruzamento.")
    else:
        st.dataframe(
            sem_alteracao.drop(columns=["Observação"]),
            width="stretch", hide_index=True, height=350,
        )

st.warning(
    "A comparação considera apenas as bases enviadas. Se uma base "
    "contemplar somente atividades não agendadas ou pendentes, "
    "a ausência de uma O.S. não confirma mudança de status."
)
