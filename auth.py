"""PRISMA — autorização centralizada, sem armazenamento persistente de tokens.

Os tokens permanecem somente na sessão Streamlit ligada à aba aberta.
Revalidações negadas revogam o acesso; quedas transitórias preservam os
tokens em memória, mas BLOQUEIAM toda ação até a próxima validação.
Fechar/recarregar a aba não recupera o login; não usamos cookies persistentes.
"""
from datetime import datetime, timedelta, timezone
import streamlit as st
from prisma_backend import (ErroPRISMA, ErroPRISMAIndisponivel, MODULOS, auditar, permissoes_efetivas,
                           permissoes_usuario, permissoes_por_perfil, perfil_de_usuario, bootstrap_admin,
                           renovar, usuario_autenticado)

_REVALIDAR_SEGUNDOS=25
_PULSO_SESSAO="120s"


def _limpar():
    for k in (
        "prisma_tokens", "prisma_ultima_validacao", "prisma_usuario_id", "m3_avisos", "m3_destino", "m3_aba_alerta", "m3_aviso_falha",
        "prisma_permissoes", "prisma_erro_temporario", "pd_alertas", "pd_destino_alerta", "pd_foco_alerta",
    ):
        st.session_state.pop(k, None)
    for k in ("autenticado", "perfil", "modulos", "usuario_logado"):
        st.session_state.pop(k, None)


def sessao_temporariamente_indisponivel():
    """Falha de infraestrutura em sessão já validada, sem autorizar ações."""
    return bool(st.session_state.get("prisma_erro_temporario"))


def _bloquear_temporariamente():
    """Não apaga refresh token, mas nunca mantém acesso durante a falha."""
    if not (
        isinstance(st.session_state.get("prisma_ultima_validacao"), datetime)
        and st.session_state.get("prisma_usuario_id")
        and isinstance(st.session_state.get("prisma_tokens"), dict)
    ):
        _limpar()
        return
    # Não basta retornar False: outros módulos podem consultar a flag antiga.
    st.session_state["autenticado"] = False
    st.session_state["prisma_erro_temporario"] = True

def iniciar_sessao(tokens):
    """Valida uma nova sessão e registra um único login autorizado.

    O registro ocorre apenas aqui, e não em verificar_autenticacao(), pois essa
    função é executada repetidamente pelo Streamlit e durante a revalidação.
    Se o banco não confirmar o log, a sessão não é liberada sem auditoria.
    """
    _limpar()
    if not isinstance(tokens,dict) or not tokens.get("access_token") or not tokens.get("refresh_token"):
        return False
    st.session_state["prisma_tokens"]=tokens
    if not verificar_autenticacao(forcar=True):
        _limpar()  # Nunca guardar token de login que não foi validado.
        return False
    try:
        auditar(st.session_state["prisma_usuario_id"], "login", detalhes="Login autorizado no PRISMA",
                modulo="autenticacao", tipo="LOGIN")
    except ErroPRISMA:
        _limpar()
        raise ErroPRISMA("Não foi possível registrar o login na auditoria. "
                         "O acesso não foi liberado; contate a administração.") from None
    return True

def verificar_autenticacao(forcar=False):
    tokens = st.session_state.get("prisma_tokens")
    if not isinstance(tokens, dict):
        return False
    agora = datetime.now(timezone.utc)
    ultima = st.session_state.get("prisma_ultima_validacao")
    if (
        not forcar
        and not sessao_temporariamente_indisponivel()
        and st.session_state.get("autenticado")
        and isinstance(ultima, datetime)
        and (agora - ultima).total_seconds() < _REVALIDAR_SEGUNDOS
    ):
        return True

    try:
        valido_ate = float(tokens.get("prisma_expira_em", 0))
        if not valido_ate:
            valido_ate = agora.timestamp() + float(tokens.get("expires_in", 300))
            tokens["prisma_expira_em"] = valido_ate

        if agora.timestamp() > valido_ate - 75:
            novo = renovar(tokens["refresh_token"])
            if (
                not isinstance(novo, dict)
                or not novo.get("access_token")
                or not novo.get("refresh_token")
            ):
                raise ErroPRISMA("Sessão expirada")
            novo["prisma_expira_em"] = (
                agora.timestamp() + float(novo.get("expires_in", 300))
            )
            st.session_state["prisma_tokens"] = tokens = novo

        user = usuario_autenticado(tokens["access_token"])
        if not user or not user.get("id") or not user.get("email_confirmed_at"):
            raise ErroPRISMA("E-mail não confirmado")

        bootstrap_admin(user)
        perfil = perfil_de_usuario(user["id"])
        if not perfil or perfil.get("status") != "ativo":
            raise ErroPRISMA("Acesso pendente ou bloqueado")
        if str(perfil.get("email", "")).lower() != str(user.get("email", "")).lower():
            raise ErroPRISMA("Conta divergente")

        permissoes = permissoes_efetivas(
            perfil["perfil"], permissoes_usuario(user["id"]),
            permissoes_por_perfil()
        )
        st.session_state.update({
            "autenticado": True,
            "usuario_logado": perfil.get("nome") or user["email"],
            "prisma_usuario_id": user["id"],
            "perfil": perfil["perfil"],
            "modulos": [
                m for m in MODULOS if permissoes.get((m, "visualizar"), False)
            ],
            "prisma_permissoes": permissoes,
            "prisma_ultima_validacao": agora,
            "prisma_erro_temporario": False,
        })
        return True

    except ErroPRISMAIndisponivel:
        # Falha transitória não equivale a revogação. Preserva os tokens
        # apenas em memória; consultas e ações permanecem BLOQUEADAS.
        _bloquear_temporariamente()
        return False
    except (ErroPRISMA, KeyError, TypeError, ValueError):
        # Credencial rejeitada, perfil revogado ou resposta inválida.
        _limpar()
        return False


@st.fragment(run_every=_PULSO_SESSAO)
def _pulso_autenticado():
    """Mantém a renovação/validação em abas abertas sem rerun do módulo."""
    if not verificar_autenticacao():
        st.rerun(scope="app")


def monitorar_sessao_autenticada():
    _pulso_autenticado()
    # O painel e os diálogos revalidam o acesso dentro de fragmentos.
    # A central deve ser montada uma única vez, na página principal.
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        ctx = get_script_run_ctx()
        if ctx and (getattr(ctx, "current_fragment_id", None) or "pd_central" in getattr(ctx, "widget_user_keys_this_run", ())):
            return
        if verificar_autenticacao():
            from alertas_direcionamento import central
            central()
    except Exception:
        import logging
        logging.exception("Não foi possível montar a central de alertas")


@st.fragment(run_every=_PULSO_SESSAO)
def monitorar_recuperacao_sessao():
    """Retoma a página após a volta do Supabase, sem pedir a senha."""
    if sessao_temporariamente_indisponivel():
        if verificar_autenticacao(forcar=True):
            st.rerun(scope="app")
        elif not sessao_temporariamente_indisponivel():
            st.rerun(scope="app")


def exibir_sessao_indisponivel():
    """Interrompe o acesso sem descartar tokens em falhas recuperáveis."""
    st.warning(
        "O serviço de autenticação está temporariamente indisponível. "
        "Seu login não foi descartado. O acesso fica suspenso até uma "
        "nova validação segura; a página tentará recuperá-lo automaticamente."
    )
    monitorar_recuperacao_sessao()
    if st.button("Tentar reconectar", key="prisma_tentar_reconectar"):
        st.rerun()
    st.stop()

def tem_acesso_modulo(modulo):
    if not verificar_autenticacao():
        return False
    if str(modulo) == "10" and st.session_state.get("perfil") not in {"admin", "usuario"}:
        return False
    if str(modulo) == "9" and str(st.session_state.get("perfil") or "").strip().lower() != "admin":
        return False
    return bool(
        st.session_state.get("prisma_permissoes", {}).get((str(modulo), "visualizar"), False)
    )

def pode_executar_acao(modulo,acao):
    if acao not in ("visualizar","criar","importar","editar","excluir","exportar","relatorios"):
        return False
    if not verificar_autenticacao():
        return False
    if str(modulo) == "10" and st.session_state.get("perfil") not in {"admin", "usuario"}:
        return False
    if str(modulo) == "9" and str(st.session_state.get("perfil") or "").strip().lower() != "admin":
        return False
    if st.session_state.get("perfil") != "admin":
        # Segunda trava para ações de escrita, inclusive após sessões abertas.
        from prisma_manutencao import situacao
        try:
            ativo, _ = situacao(modulo)
        except ErroPRISMA:
            return False
        if ativo:
            return False
    return bool(
        st.session_state.get("prisma_permissoes",{}).get((str(modulo),str(acao)),False)
        and st.session_state.get("prisma_permissoes",{}).get((str(modulo),"visualizar"),False)
    )

def exigir_acesso_modulo(modulo, *, montar_alertas=True):
    if not verificar_autenticacao():
        if sessao_temporariamente_indisponivel():
            exibir_sessao_indisponivel()
        st.error("Sessão não iniciada ou expirada. Entre pelo PRISMA.")
        if st.button("Ir para login",key="prisma_ir_login_"+str(modulo)):
            st.switch_page("app.py")
        st.stop()
    from prisma_manutencao import verificar_manutencao, monitorar_manutencao
    verificar_manutencao(modulo)
    monitorar_manutencao(modulo)
    if not tem_acesso_modulo(modulo):
        if sessao_temporariamente_indisponivel():
            exibir_sessao_indisponivel()
        st.error("Você não possui autorização para acessar este módulo.")
        st.stop()
    if montar_alertas:
        monitorar_sessao_autenticada()
    else:
        _pulso_autenticado()

def exigir_acao(modulo,acao):
    if not pode_executar_acao(modulo,acao):
        st.error("Seu usuário não possui permissão para executar esta ação.")
        st.stop()

def obter_modulos_perfil(perfil):
    # Compatibilidade com chamadas legadas: preferir as permissões da sessão.
    if perfil!=st.session_state.get("perfil"):return []
    return list(st.session_state.get("modulos",[]))

def obter_modulos_usuario():
    return list(st.session_state.get("modulos",[])) if verificar_autenticacao() else []

# Cada módulo deverá chamar esta função DEPOIS da alteração efetivamente concluída.
# A chamada não substitui exigir_acao nem torna uma gravação externa atômica.
_TIPOS_OPERACIONAIS = {
    "criar": "CRIACAO", "gravar": "GRAVACAO", "importar": "GRAVACAO",
    "editar": "ALTERACAO", "excluir": "EXCLUSAO",
}


def registrar_atividade(modulo, acao, *, registro_id=None, detalhes=""):
    """Audita uma criação, gravação, edição ou exclusão realizada com sucesso.

    Uso futuro: registrar_atividade("3", "editar", registro_id="evento-152",
                                   detalhes="Evento operacional atualizado")
    Não registrar consultas, exportações ou apenas navegação.
    """
    if not verificar_autenticacao():
        raise ErroPRISMA("Não foi possível identificar o usuário para a auditoria.")
    modulo = str(modulo).strip()
    acao = str(acao).strip().lower()
    if modulo not in MODULOS:
        raise ErroPRISMA("Módulo inválido no registro de auditoria.")
    if acao not in _TIPOS_OPERACIONAIS:
        raise ErroPRISMA("A auditoria aceita somente ações que modificam dados.")
    auditar(st.session_state["prisma_usuario_id"], acao, detalhes=detalhes,
            modulo=modulo, tipo=_TIPOS_OPERACIONAIS[acao], registro_id=registro_id)


def fazer_logout():
    _limpar()
