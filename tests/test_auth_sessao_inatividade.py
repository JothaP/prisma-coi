"""Regressões da autenticação PRISMA após suspensão de aba ou falhas Supabase.

Não acessa Supabase, não persiste token e não faz login real.
Executa as funções de auth.py isoladamente com serviços simulados.
"""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import ast
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
AUTH = ROOT / "auth.py"
BACKEND = ROOT / "prisma_backend.py"


def preparar_ambiente():
    arvore_backend = ast.parse(BACKEND.read_text("utf-8"))
    classes = [
        no for no in arvore_backend.body
        if isinstance(no, ast.ClassDef)
        and no.name in {"ErroPRISMA", "ErroPRISMAIndisponivel"}
    ]
    assert len(classes) == 2
    ambiente = {}
    exec(
        compile(ast.Module(body=classes, type_ignores=[]), str(BACKEND), "exec"),
        ambiente,
    )
    erro = ambiente["ErroPRISMA"]
    indisponivel = ambiente["ErroPRISMAIndisponivel"]

    st = SimpleNamespace(
        session_state={},
        fragment=lambda **kwargs: (lambda f: f),
    )
    calls = {"renovacao": 0, "auditorias": 0}

    def usuario(_):
        return {
            "id": "user-1", "email": "teste@empresa.com",
            "email_confirmed_at": "2026-12-05T12:00:00Z",
        }

    def perfil(_):
        return {
            "email": "teste@empresa.com", "nome": "Teste",
            "perfil": "usuario", "status": "ativo",
        }

    def renovar(_):
        calls["renovacao"] += 1
        return {
            "access_token": "novo-token",
            "refresh_token": "novo-refresh",
            "expires_in": 3600,
        }

    ambiente.update({
        "st": st, "datetime": datetime, "timezone": timezone,
        "ErroPRISMA": erro, "ErroPRISMAIndisponivel": indisponivel,
        "MODULOS": ("4",),
        "usuario_autenticado": usuario, "perfil_de_usuario": perfil,
        "bootstrap_admin": lambda _: None,
        "permissoes_usuario": lambda _: [],
        "permissoes_por_perfil": lambda: [],
        "permissoes_efetivas": lambda *_: {
            ("4", "visualizar"): True, ("4", "criar"): True,
        },
        "renovar": renovar,
        "auditar": lambda *_args, **_kwargs: calls.__setitem__(
            "auditorias", calls["auditorias"] + 1
        ),
    })
    arvore = ast.parse(AUTH.read_text("utf-8"))
    funcoes = []
    for no in arvore.body:
        if isinstance(no, ast.Assign):
            if any(isinstance(t, ast.Name)
                   and t.id in {"_REVALIDAR_SEGUNDOS", "_PULSO_SESSAO"}
                   for t in no.targets):
                funcoes.append(no)
        if isinstance(no, ast.FunctionDef):
            funcoes.append(no)
    exec(compile(ast.Module(body=funcoes, type_ignores=[]), str(AUTH), "exec"),
         ambiente)
    return ambiente, st.session_state, calls


class TesteSessaoInativa(unittest.TestCase):
    def setUp(self):
        self.amb, self.state, self.calls = preparar_ambiente()
        self.erro = self.amb["ErroPRISMA"]
        self.offline = self.amb["ErroPRISMAIndisponivel"]

    def login(self):
        ok = self.amb["iniciar_sessao"]({
            "access_token": "token-1",
            "refresh_token": "refresh-1",
            "expires_in": 3600,
        })
        self.assertTrue(ok)
        self.assertEqual(self.calls["auditorias"], 1)

    def test_login_logout_sem_persistencia_e_sem_auditoria_extra(self):
        self.login()
        self.assertTrue(self.amb["verificar_autenticacao"](forcar=True))
        self.assertEqual(self.calls["auditorias"], 1)
        self.amb["fazer_logout"]()
        self.assertFalse(self.amb["verificar_autenticacao"]())
        self.assertNotIn("prisma_tokens", self.state)
        self.assertNotIn("prisma_usuario_id", self.state)

    def test_falha_transitoria_preserva_token_mas_bloqueia_permissao(self):
        self.login()
        token = self.state["prisma_tokens"].copy()

        def offline(_):
            raise self.offline("Rede indisponível")

        self.amb["usuario_autenticado"] = offline
        self.assertFalse(self.amb["verificar_autenticacao"](forcar=True))
        self.assertTrue(self.amb["sessao_temporariamente_indisponivel"]())
        self.assertFalse(self.state["autenticado"])
        self.assertEqual(self.state["prisma_tokens"], token)
        self.assertFalse(self.amb["tem_acesso_modulo"]("4"))
        self.assertFalse(self.amb["verificar_autenticacao"]())
        self.assertEqual(self.calls["auditorias"], 1)

        self.amb["usuario_autenticado"] = lambda _: {
            "id": "user-1", "email": "teste@empresa.com",
            "email_confirmed_at": "ok",
        }
        self.assertTrue(self.amb["verificar_autenticacao"](forcar=True))
        self.assertFalse(self.amb["sessao_temporariamente_indisponivel"]())
        self.assertTrue(self.state["autenticado"])
        self.assertTrue(self.amb["tem_acesso_modulo"]("4"))
        self.assertEqual(self.calls["auditorias"], 1)

    def test_falha_no_refresh_nao_apaga_login_validado(self):
        self.login()
        self.state["prisma_tokens"]["prisma_expira_em"] = datetime.now(timezone.utc).timestamp() - 60
        def nao_renovar(_):
            raise self.offline("HTTP 503")
        self.amb["renovar"] = nao_renovar
        self.assertFalse(self.amb["verificar_autenticacao"](forcar=True))
        self.assertIn("prisma_tokens", self.state)
        self.assertTrue(self.amb["sessao_temporariamente_indisponivel"]())

        self.amb["renovar"] = lambda _: {
            "access_token": "token-2", "refresh_token": "refresh-2",
            "expires_in": 3600,
        }
        self.assertTrue(self.amb["verificar_autenticacao"](forcar=True))
        self.assertEqual(self.state["prisma_tokens"]["access_token"], "token-2")
        self.assertFalse(self.amb["sessao_temporariamente_indisponivel"]())

    def test_conta_revogada_encerra_sessao_mas_nao_recupera(self):
        self.login()
        self.amb["perfil_de_usuario"] = lambda _: {
            "email": "teste@empresa.com", "perfil": "usuario",
            "status": "bloqueado",
        }
        self.assertFalse(self.amb["verificar_autenticacao"](forcar=True))
        self.assertNotIn("prisma_tokens", self.state)
        self.assertFalse(self.amb["sessao_temporariamente_indisponivel"]())

    def test_credencial_invalida_encerra_sessao(self):
        self.login()
        def invalida(_):
            raise self.erro("Credenciais inválidas")
        self.amb["usuario_autenticado"] = invalida
        self.assertFalse(self.amb["verificar_autenticacao"](forcar=True))
        self.assertNotIn("prisma_tokens", self.state)

    def test_falha_transitoria_na_primeira_entrada_nao_deixa_tokens(self):
        def offline(_):
            raise self.offline("Supabase offline")
        self.amb["usuario_autenticado"] = offline
        self.assertFalse(self.amb["iniciar_sessao"]({
            "access_token": "token", "refresh_token": "refresh",
            "expires_in": 3600,
        }))
        self.assertNotIn("prisma_tokens", self.state)
        self.assertFalse(self.amb["sessao_temporariamente_indisponivel"]())

    def test_pulso_revalida_sem_gerar_novo_login(self):
        self.login()
        self.amb["monitorar_sessao_autenticada"]()
        self.assertEqual(self.calls["auditorias"], 1)
        self.assertIn("prisma_tokens", self.state)
        texto = AUTH.read_text("utf-8")
        self.assertIn('@st.fragment(run_every=_PULSO_SESSAO)', texto)
        self.assertIn('monitorar_sessao_autenticada()', texto)
        self.assertIn('monitorar_recuperacao_sessao()', texto)

    def test_apenas_memoria_sem_cookies_e_configuracao_adequada(self):
        config = tomllib.loads(
            (ROOT / ".streamlit" / "config.toml").read_text("utf-8")
        )
        self.assertGreaterEqual(config["server"]["disconnectedSessionTTL"], 3600)
        self.assertFalse(config["client"]["showSidebarNavigation"])
        texto_auth = AUTH.read_text("utf-8")
        self.assertNotIn("set_cookie(", texto_auth)
        self.assertNotIn("localStorage", texto_auth)
        self.assertNotIn("sessionStorage", texto_auth)
        texto_app = (ROOT / "app.py").read_text("utf-8")
        self.assertIn("monitorar_sessao_autenticada()", texto_app)

    def test_erro_503_ou_429_diferente_de_401(self):
        backend = ast.parse(BACKEND.read_text("utf-8"))
        trechos = [
            no for no in backend.body
            if isinstance(no, ast.FunctionDef) and no.name == "_request"
        ]
        self.assertEqual(len(trechos), 1)
        fonte = BACKEND.read_text("utf-8")
        self.assertIn('response.status_code == 429', fonte)
        self.assertIn('response.status_code >= 500', fonte)
        self.assertIn('raise ErroPRISMAIndisponivel(', fonte)
        self.assertIn('response.status_code in (401,403)', fonte)


if __name__ == "__main__":
    unittest.main()
