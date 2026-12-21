"""PRISMA — autenticação por e-mail + base de perfis via Supabase REST.

Chaves de serviço utilizadas somente no servidor Streamlit; nunca no navegador.
O campo password e os tokens jamais são armazenados em tabelas operacionais.
"""
from __future__ import annotations
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import UUID
import re
import requests
import streamlit as st

MODULOS = {"1":"Baixa Pressão", "2":"Mapeamento de Pressão", "3":"Farol Operacional",
           "4":"Ferramentas Operacionais", "5":"Cadastros e Consultas",
           "6":"Ferramentas Adicionais", "7":"Relatórios Integrados",
           "8":"Consulta Operacional", "9":"Painel de Direcionamento", "10":"Pendências", "historico":"Módulo 3B — Farol Histórico", "teste":"Ambiente de Teste",
           "gestao":"Gestão de Acessos"}
ACOES = ("visualizar", "criar", "importar", "editar", "excluir", "exportar", "relatorios")

class ErroPRISMA(RuntimeError): pass


class ErroPRISMAIndisponivel(ErroPRISMA):
    """Falha transitória de rede/serviço: não equivale a credencial revogada."""
    pass

def configuracao():
    """Aceita chaves modernas do Supabase e, transitoriamente, as legadas.

    Ambas são enviadas no cabeçalho apikey. Apenas JWTs legados são usados
    como Bearer; chaves sb_publishable_ e sb_secret_ não são JWTs.
    """
    def obter(*nomes):
        for nome in nomes:
            valor = str(st.secrets.get(nome, "")).strip()
            if valor:
                return valor
        return ""

    cfg = {
        "PRISMA_SUPABASE_URL": obter("PRISMA_SUPABASE_URL"),
        "PRISMA_SUPABASE_ANON_KEY": obter(
            "PRISMA_SUPABASE_PUBLISHABLE_KEY", "PRISMA_SUPABASE_ANON_KEY"),
        "PRISMA_SUPABASE_SERVICE_ROLE_KEY": obter(
            "PRISMA_SUPABASE_SECRET_KEY", "PRISMA_SUPABASE_SERVICE_ROLE_KEY"),
        "PRISMA_ADMIN_EMAIL": obter("PRISMA_ADMIN_EMAIL"),
        "PRISMA_ALLOWED_EMAIL_DOMAINS": obter("PRISMA_ALLOWED_EMAIL_DOMAINS"),
    }
    nomes_visiveis = {
        "PRISMA_SUPABASE_ANON_KEY": "PRISMA_SUPABASE_PUBLISHABLE_KEY",
        "PRISMA_SUPABASE_SERVICE_ROLE_KEY": "PRISMA_SUPABASE_SECRET_KEY",
    }
    faltam = [nomes_visiveis.get(campo, campo) for campo, valor in cfg.items() if not valor]
    if faltam:
        raise ErroPRISMA("Configuração do PRISMA incompleta: " + ", ".join(faltam))
    if not cfg["PRISMA_SUPABASE_URL"].startswith("https://"):
        raise ErroPRISMA("PRISMA_SUPABASE_URL deve utilizar HTTPS.")
    return cfg

def dominio_permitido(email):
    cfg=configuracao()
    email=str(email).strip().lower()
    permitidos={p.strip().lower().lstrip('@') for p in cfg["PRISMA_ALLOWED_EMAIL_DOMAINS"].split(",") if p.strip()}
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email)) and email.rsplit("@",1)[1] in permitidos

def _request(method,path,*, admin=False,bearer=None,payload=None,params=None):
    cfg=configuracao()
    key=cfg["PRISMA_SUPABASE_SERVICE_ROLE_KEY"] if admin else cfg["PRISMA_SUPABASE_ANON_KEY"]
    cab={"apikey": key, "Content-Type": "application/json"}
    if admin and bearer:
        raise ErroPRISMA("Chamada administrativa não aceita token do usuário")
    if bearer:
        cab["Authorization"] = "Bearer " + bearer
    elif not key.startswith(("sb_publishable_", "sb_secret_")):
        # Compatibilidade temporária: as chaves legadas são JWTs.
        cab["Authorization"] = "Bearer " + key
    try:
        response=requests.request(method,cfg["PRISMA_SUPABASE_URL"].rstrip("/")+path,
                                  headers=cab,json=payload,params=params,timeout=16)
    except requests.RequestException as exc:
        raise ErroPRISMAIndisponivel("Serviço de autenticação indisponível. Tente novamente.") from exc
    if response.status_code >= 400:
        # Falhas 429/5xx são transitórias; 401/403 continuam negando acesso.
        # Não transformar uma indisponibilidade em logout definitivo.
        if response.status_code == 429 or response.status_code >= 500:
            raise ErroPRISMAIndisponivel(
                "Serviço de autenticação temporariamente indisponível "
                f"(HTTP {response.status_code})."
            )
        # Não divulgar URLs, chaves ou detalhes de bancos. Erros de API de autenticação são genéricos.
        if response.status_code in (401,403): msg="Credenciais inválidas ou operação não autorizada."
        elif response.status_code==404: msg="Serviço ou tabelas do PRISMA não configurados."
        else:
            corpo=response.json() if "json" in response.headers.get("content-type","") else {}
            detalhe=str(corpo.get("msg") or corpo.get("message") or corpo.get("error_description") or "")
            msg=detalhe[:180] if (not admin and path.startswith('/auth/v1/')) else "Erro no serviço de usuários (código HTTP %s)."%response.status_code
        raise ErroPRISMA(msg)
    if not response.content:return None
    return response.json() if "json" in response.headers.get("content-type","") else None

def cadastrar(email,senha,nome):
    if not dominio_permitido(email): raise ErroPRISMA("Utilize um e-mail de domínio corporativo autorizado.")
    if len(senha)<12: raise ErroPRISMA("Use uma senha com no mínimo 12 caracteres.")
    if len(str(nome).strip())<3: raise ErroPRISMA("Informe seu nome completo.")
    return _request("POST","/auth/v1/signup",payload={"email":email.strip().lower(),"password":senha,"data":{"nome":nome.strip()}})

def confirmar(email,codigo,tipo="signup"):
    if not dominio_permitido(email): raise ErroPRISMA("E-mail corporativo inválido.")
    if tipo not in ("signup","recovery"):raise ErroPRISMA("Tipo de verificação inválido")
    return _request("POST","/auth/v1/verify",payload={"email":email.strip().lower(),"token":codigo.strip(),"type":tipo})


def reenviar_confirmacao(email):
    """Reenvia o código de confirmação sem recriar nem aprovar a conta."""
    if not dominio_permitido(email):
        raise ErroPRISMA("Informe um e-mail corporativo válido.")
    return _request("POST", "/auth/v1/resend",
                    payload={"email":email.strip().lower(), "type":"signup"})


def entrar(email,senha):
    return _request("POST","/auth/v1/token",params={"grant_type":"password"},payload={"email":email.strip().lower(),"password":senha})

def renovar(refresh_token):
    return _request("POST","/auth/v1/token",params={"grant_type":"refresh_token"},payload={"refresh_token":refresh_token})

def usuario_autenticado(access_token):
    return _request("GET","/auth/v1/user",bearer=access_token)

def pedir_recuperacao(email):
    if not dominio_permitido(email):raise ErroPRISMA("Informe o e-mail corporativo cadastrado.")
    return _request("POST","/auth/v1/recover",payload={"email":email.strip().lower()})

def mudar_senha_token(access_token,nova_senha):
    if len(nova_senha)<12:raise ErroPRISMA("Use uma senha com no mínimo 12 caracteres.")
    return _request("PUT","/auth/v1/user",bearer=access_token,payload={"password":nova_senha})

def _tabela(tabela,*,method="GET",params=None,payload=None,prefer=None):
    cfg=configuracao()
    key=cfg["PRISMA_SUPABASE_SERVICE_ROLE_KEY"]
    headers={"apikey": key, "Content-Type": "application/json"}
    if not key.startswith(("sb_publishable_", "sb_secret_")):
        headers["Authorization"] = "Bearer " + key
    if prefer:headers["Prefer"]=prefer
    try:
        r=requests.request(method,cfg["PRISMA_SUPABASE_URL"].rstrip("/")+"/rest/v1/"+tabela,
                           headers=headers,params=params,json=payload,timeout=16)
    except requests.RequestException as exc:raise ErroPRISMAIndisponivel("Banco de permissões indisponível.") from exc
    if r.status_code == 429 or r.status_code >= 500:
        raise ErroPRISMAIndisponivel(
            f"Banco de permissões temporariamente indisponível (HTTP {r.status_code})."
        )
    if r.status_code>=400:raise ErroPRISMA("Falha na consulta de permissões (HTTP %s). Verifique a instalação SQL."%r.status_code)
    return r.json() if r.content and "json" in r.headers.get("content-type","") else []

def perfil_de_usuario(user_id):
    rows=_tabela("prisma_perfis",params={"id":"eq."+str(user_id),"select":"id,email,nome,perfil,status"})
    return rows[0] if rows else None

def bootstrap_admin(user):
    cfg=configuracao()
    email=str(user.get("email","")).lower()
    if not user.get("email_confirmed_at") or email != cfg["PRISMA_ADMIN_EMAIL"].lower():return
    p=perfil_de_usuario(user["id"])
    if not p or p.get("status")!="pendente":return
    # A promoção inicial só é possível se não existir administrador ativo.
    admin_atual=_tabela("prisma_perfis",params={"perfil":"eq.admin","status":"eq.ativo","select":"id","limit":"1"})
    if admin_atual:return
    _tabela("prisma_perfis",method="PATCH",params={"id":"eq."+user["id"]},
            payload={"perfil":"admin","status":"ativo"},prefer="return=minimal")
    auditar(user["id"], "bootstrap_admin", user["id"], "Primeira conta administrativa",
            modulo="gestao", tipo="ALTERACAO")

def permissoes_usuario(user_id):
    return _tabela("prisma_permissoes",params={"usuario_id":"eq."+str(user_id),"select":"modulo,acao,permitido"})


def permissoes_por_perfil():
    """Consulta as permissões padrão personalizadas (uso apenas no servidor).

    A tabela é protegida por RLS e acessada exclusivamente pela chave de
    serviço do backend. A ausência de linhas preserva os padrões legados.
    Erros de acesso NÃO são interpretados como tabela vazia.
    """
    linhas = _tabela(
        "prisma_permissoes_perfil",
        params={"select":"perfil,modulo,acao,permitido","limit":"1000"},
    )
    if not isinstance(linhas, list):
        raise ErroPRISMA("Resposta inválida das permissões padrão por perfil.")
    return linhas


def permissoes_padrao(perfil, regras_perfil=None):
    """Padrões legados, seguidos das personalizações do perfil no Supabase."""
    if perfil == "admin":
        return {(m,a):True for m in MODULOS for a in ACOES}
    permitidos = {str(i) for i in range(1,9)} if perfil == "usuario" else {"1","3","8"}
    base = {(m,a): (
        m in permitidos and (
            perfil != "operador" or a in ("visualizar","exportar","relatorios")
        )
    ) for m in MODULOS for a in ACOES}
    # Módulo 10 tem acesso fixo por perfil, inclusive no espelhamento.
    if perfil == "usuario":
        for acao in ("visualizar", "criar", "editar"):
            base[("10", acao)] = True
    if perfil in {"usuario","operador"}:
        for item in (regras_perfil or []):
            modulo, acao = item.get("modulo"), item.get("acao")
            if (item.get("perfil") == perfil
                    and (modulo, acao) in base
                    and modulo not in {"gestao", "9", "10"}):
                base[(modulo,acao)] = item.get("permitido") is True
    return base


def permissoes_efetivas(perfil, linhas, regras_perfil=None):
    """Precedência: administrador > individual > padrão do perfil > legado.

    Gestão de Acessos e o Módulo 9 — Painel de Direcionamento são exclusivos
    do administrador.
    """
    base = permissoes_padrao(perfil, regras_perfil)
    if perfil != "admin":
        for r in linhas:
            modulo, acao = r.get("modulo"), r.get("acao")
            if (modulo,acao) in base and modulo not in {"gestao", "9", "10"}:
                base[(modulo,acao)] = r.get("permitido") is True
        # Exceções individuais antigas não podem reabrir o Módulo 9.
        for acao in ACOES:
            base[("9", acao)] = False
    for acao in ACOES:
        base[("gestao",acao)] = perfil == "admin"
    return base

def _exigir_admin_permissoes(ator):
    administrador = perfil_de_usuario(ator)
    if not administrador or administrador.get("perfil") != "admin" or administrador.get("status") != "ativo":
        raise ErroPRISMA("A configuração de perfis exige um administrador ativo.")


def salvar_permissoes_por_perfil(ator, perfil, matriz):
    """Atualiza apenas as regras do tipo de usuário, sem alterar exceções individuais."""
    _exigir_admin_permissoes(ator)
    if perfil not in {"usuario","operador"}:
        raise ErroPRISMA("Somente os perfis Usuário e Operador podem ser configurados.")
    modulos_editaveis = [m for m in MODULOS if m not in {"gestao", "9", "10"}]
    esperadas = {(modulo,acao) for modulo in modulos_editaveis for acao in ACOES}
    if not isinstance(matriz, dict) or set(matriz) != esperadas:
        raise ErroPRISMA("A matriz de permissões do perfil está incompleta ou inválida.")
    if any(type(valor) is not bool for valor in matriz.values()):
        raise ErroPRISMA("As permissões precisam ser valores booleanos.")
    linhas = [
        {"perfil":perfil, "modulo":modulo, "acao":acao, "permitido":matriz[(modulo,acao)]}
        for modulo,acao in sorted(esperadas)
    ]
    _tabela(
        "prisma_permissoes_perfil", method="POST",
        params={"on_conflict":"perfil,modulo,acao"}, payload=linhas,
        prefer="resolution=merge-duplicates,return=minimal",
    )
    auditar(
        ator, "alterar_permissoes_perfil",
        detalhes=f"Perfil {perfil}: {len(linhas)} regras padrão atualizadas",
        modulo="gestao", tipo="ALTERACAO", registro_id=perfil,
    )


def restaurar_permissoes_do_perfil(ator, alvo):
    """Remove exceções individuais para voltar à herança do perfil."""
    _exigir_admin_permissoes(ator)
    if str(ator) == str(alvo):
        raise ErroPRISMA("Não é permitido restaurar as próprias permissões administrativas.")
    usuario = perfil_de_usuario(alvo)
    if not usuario:
        raise ErroPRISMA("Usuário não encontrado.")
    if usuario.get("perfil") == "admin":
        raise ErroPRISMA("Administradores não podem ter suas permissões restauradas aqui.")
    _tabela(
        "prisma_permissoes", method="DELETE",
        params={"usuario_id":"eq."+str(alvo)}, prefer="return=minimal",
    )
    auditar(
        ator, "restaurar_permissoes_perfil", alvo,
        f"Exceções individuais removidas; perfil={usuario['perfil']}",
        modulo="gestao", tipo="EXCLUSAO",
    )


def listar_perfis():
    return _tabela("prisma_perfis",params={"select":"id,email,nome,perfil,status,criado_em","order":"criado_em.desc","limit":"500"})


def _verificar_admin_email(ator, alvo):
    """Garante autorização por perfil ativo e identidade de destino válida."""
    administrador = perfil_de_usuario(ator)
    if (not administrador or administrador.get("perfil") != "admin"
            or administrador.get("status") != "ativo"):
        raise ErroPRISMA("A confirmação manual de e-mail é exclusiva de administradores ativos.")
    try:
        alvo_id = str(UUID(str(alvo)))
    except (ValueError, TypeError, AttributeError):
        raise ErroPRISMA("Identificador de usuário inválido.") from None
    perfil = perfil_de_usuario(alvo_id)
    if not perfil:
        raise ErroPRISMA("Usuário não encontrado na Gestão de Acessos.")
    return alvo_id, perfil


def _usuario_auth_para_confirmacao(alvo_id, perfil):
    """Consulta o Auth com chave administrativa, exclusivamente no servidor."""
    resposta = _request("GET", "/auth/v1/admin/users/" + quote(alvo_id, safe=""), admin=True)
    usuario = resposta.get("user", resposta) if isinstance(resposta, dict) else None
    if not isinstance(usuario, dict) or str(usuario.get("id")) != alvo_id:
        raise ErroPRISMA("Não foi possível validar a conta no Supabase Auth.")
    email_auth = str(usuario.get("email") or "").strip().lower()
    email_perfil = str(perfil.get("email") or "").strip().lower()
    if not email_auth or email_auth != email_perfil or not dominio_permitido(email_auth):
        raise ErroPRISMA(
            "E-mail divergente ou não autorizado entre Supabase Auth e PRISMA. "
            "A confirmação foi bloqueada."
        )
    return usuario


def consultar_confirmacao_email_admin(ator, alvo):
    """Status da verificação real do Supabase, não da aprovação do PRISMA."""
    alvo_id, perfil = _verificar_admin_email(ator, alvo)
    usuario = _usuario_auth_para_confirmacao(alvo_id, perfil)
    return {
        "email": str(usuario["email"]).strip().lower(),
        "confirmado": bool(usuario.get("email_confirmed_at")),
    }


def confirmar_email_manualmente(ator, alvo, email_digitado, *, identidade_verificada=False):
    """Confirma apenas o e-mail no Auth; não muda perfil, status ou permissões.

    O usuário deve ter sido validado por um administrador por canal independente.
    O token de serviço nunca sai do servidor Streamlit.
    """
    alvo_id, perfil = _verificar_admin_email(ator, alvo)
    email_perfil = str(perfil.get("email") or "").strip().lower()
    if not identidade_verificada:
        raise ErroPRISMA("Confirme a verificação prévia da identidade por canal confiável.")
    if str(email_digitado or "").strip().lower() != email_perfil:
        raise ErroPRISMA("Digite exatamente o e-mail do usuário selecionado para confirmar.")
    usuario = _usuario_auth_para_confirmacao(alvo_id, perfil)
    if usuario.get("email_confirmed_at"):
        return False

    # Equivalente ao supabase.auth.admin.updateUserById(id, {email_confirm: true}).
    resposta = _request(
        "PUT", "/auth/v1/admin/users/" + quote(alvo_id, safe=""),
        admin=True, payload={"email_confirm": True},
    )
    usuario_atualizado = (
        resposta.get("user", resposta) if isinstance(resposta, dict) else None
    )
    if (not isinstance(usuario_atualizado, dict)
            or str(usuario_atualizado.get("id")) != alvo_id
            or not usuario_atualizado.get("email_confirmed_at")):
        # Alguns gateways não retornam o usuário atualizado: consulta novamente.
        usuario_atualizado = _usuario_auth_para_confirmacao(alvo_id, perfil)
        if not usuario_atualizado.get("email_confirmed_at"):
            raise ErroPRISMA("O Supabase não confirmou a alteração do e-mail.")

    try:
        auditar(
            ator, "confirmar_email_admin", alvo_id,
            "Confirmação manual de e-mail após validação independente de identidade; "
            "aprovação e permissões mantidas",
            modulo="gestao", tipo="ALTERACAO",
        )
    except ErroPRISMA as erro:
        raise ErroPRISMA(
            "O e-mail foi confirmado, mas a auditoria falhou. "
            "Comunique o incidente à administração para regularizar o registro."
        ) from erro
    return True


def auditar(ator, acao, alvo=None, detalhes="", *, modulo=None, tipo=None,
            resultado="SUCESSO", registro_id=None):
    """Grava um evento persistente de auditoria no Supabase (somente servidor).

    Preserva os quatro argumentos posicionais utilizados pela Gestão de Acessos.
    Não registrar senhas, tokens, conteúdo de planilhas ou dados sensíveis em detalhes.
    """
    if not ator or not str(acao).strip():
        raise ErroPRISMA("Evento de auditoria sem autor ou ação.")
    acao = str(acao).strip().lower()
    tipos_legados = {
        "bootstrap_admin": "ALTERACAO", "alterar_conta": "ALTERACAO",
        "alterar_permissoes": "ALTERACAO", "login": "LOGIN",
    }
    if tipo is None:
        tipo = tipos_legados.get(acao)
    if modulo is None and acao in ("bootstrap_admin", "alterar_conta", "alterar_permissoes"):
        modulo = "gestao"
    resultado = str(resultado).strip().upper()
    if resultado not in ("SUCESSO", "FALHA"):
        raise ErroPRISMA("Resultado de auditoria inválido.")
    if tipo is not None:
        tipo = str(tipo).strip().upper()
        if tipo not in ("LOGIN", "CRIACAO", "GRAVACAO", "ALTERACAO", "EXCLUSAO"):
            raise ErroPRISMA("Tipo de auditoria inválido.")
    payload = {
        "autor_id": str(ator), "acao": acao,
        "alvo_id": str(alvo) if alvo else None,
        "detalhes": str(detalhes or "")[:500],
        "modulo": str(modulo).strip() if modulo else None,
        "tipo": tipo, "resultado": resultado,
        "registro_id": str(registro_id)[:160] if registro_id is not None else (
            str(alvo) if alvo else None),
    }
    # A identificação nominal do autor é preenchida pelo banco via trigger,
    # para manter um retrato histórico mesmo se a conta for posteriormente excluída.
    _tabela("prisma_auditoria", method="POST", payload=payload,
            prefer="return=minimal")

def atualizar_usuario(ator,alvo,perfil,status):
    if perfil not in {"admin","usuario","operador"} or status not in {"pendente","ativo","bloqueado"}:
        raise ErroPRISMA("Perfil ou status inválido")
    atual=perfil_de_usuario(alvo)
    if not atual:raise ErroPRISMA("Usuário não encontrado")
    if str(ator)==str(alvo) and (perfil!="admin" or status!="ativo"):
        raise ErroPRISMA("Não é possível remover sua própria administração.")
    if atual["perfil"]=="admin" and atual["status"]=="ativo" and (perfil!="admin" or status!="ativo"):
        outros=_tabela("prisma_perfis",params={"perfil":"eq.admin","status":"eq.ativo","select":"id"})
        if len(outros)<2:raise ErroPRISMA("Não é possível bloquear o último administrador.")
    _tabela("prisma_perfis",method="PATCH",params={"id":"eq."+str(alvo)},
            payload={"perfil":perfil,"status":status},prefer="return=minimal")
    auditar(ator, "alterar_conta", alvo, f"Perfil={perfil}; Status={status}",
            modulo="gestao", tipo="ALTERACAO")

def salvar_permissoes(ator,alvo,matriz,*,origem_id=None):
    if str(ator)==str(alvo):raise ErroPRISMA("Permissões administrativas próprias não podem ser alteradas aqui.")
    perfil=perfil_de_usuario(alvo)
    if not perfil:raise ErroPRISMA("Usuário não encontrado")
    if perfil["perfil"]=="admin":raise ErroPRISMA("As permissões de administradores são gerenciadas pelo perfil.")
    itens=[{"usuario_id":str(alvo),"modulo":m,"acao":a,"permitido":bool(v)} for (m,a),v in matriz.items()
            if m in MODULOS and m not in {"gestao", "9", "10"} and a in ACOES]
    _tabela("prisma_permissoes",method="POST",params={"on_conflict":"usuario_id,modulo,acao"},
            payload=itens,prefer="resolution=merge-duplicates,return=minimal")
    detalhes=(f"Espelhamento das permissões de {origem_id}; {len(itens)} permissões atualizadas"
              if origem_id else f"{len(itens)} permissões atualizadas")
    auditar(ator, "alterar_permissoes", alvo, detalhes,
            modulo="gestao", tipo="ALTERACAO")


def espelhar_permissoes(ator,origem_id,destino_id):
    """Replica TODAS as permissões efetivas, não apenas as personalizações.

    Mantém perfil, situação e a exclusividade da Gestão de Acessos.
    Pode configurar uma conta pendente, mas nunca usa uma conta inativa como modelo.
    """
    administrador=perfil_de_usuario(ator)
    if not administrador or administrador.get("perfil")!="admin" or administrador.get("status")!="ativo":
        raise ErroPRISMA("Somente um administrador ativo pode espelhar permissões.")
    if str(origem_id)==str(destino_id):
        raise ErroPRISMA("Selecione contas diferentes para origem e destino.")
    origem=perfil_de_usuario(origem_id)
    destino=perfil_de_usuario(destino_id)
    if not origem or not destino:
        raise ErroPRISMA("Usuário de origem ou destino não encontrado.")
    if origem.get("status")!="ativo":
        raise ErroPRISMA("O usuário modelo precisa estar ativo.")
    if destino.get("perfil")=="admin":
        raise ErroPRISMA("Permissões de administradores são determinadas pelo perfil.")
    matriz=permissoes_efetivas(
        origem["perfil"], permissoes_usuario(origem_id), permissoes_por_perfil()
    )
    salvar_permissoes(ator,destino_id,matriz,origem_id=origem_id)

