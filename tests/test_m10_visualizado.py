import unittest
from test_m10_destino import carregar


class Visualizado(unittest.TestCase):
    def setUp(self):
        self.m = carregar()
        self.item = dict(id="p", versao=1, direcionado_a="ana", destinatario="Ana",
                         criado_em="2026-12-23T11:00:00Z", titulo="Verificar", descricao="")

    def test_confirmacao_sem_encerrar(self):
        self.m.salvar(self.item, visualizar=True)
        chamada = self.m._tabela.call_args.kwargs
        self.assertEqual(chamada["method"], "PATCH")
        self.assertEqual(chamada["params"], dict(select="id", id="eq.p", versao="eq.1",
            atendido_em="is.null", visualizado_em="is.null", direcionado_a="eq.ana"))
        self.assertIn("visualizado_em", chamada["payload"])
        self.assertNotIn("atendido_em", chamada["payload"])
        self.assertEqual(chamada["payload"]["versao"], 2)

    def test_recusa(self):
        for caso in [dict(direcionado_a=None), dict(direcionado_a="bia"),
                     dict(visualizado_em="ontem"), dict(atendido_em="hoje")]:
            with self.assertRaises(ValueError):
                self.m.salvar(self.item | caso, visualizar=True)
        self.m._tabela.assert_not_called()

    def test_aviso_individual(self):
        for novos, chave in [(["ana","bia"], "m10_aviso_novo"), (["bia"], "m10_aviso_pessoal")]:
            self.m._tabela.return_value = [dict(total=3, destinatarios=["ana","bia"], sem_confirmacao=novos)]
            self.assertEqual(self.m.aviso_no_sino(), "ana" in novos)
            self.m.st.container.assert_called_with(key=chave)
        self.m.st.session_state["prisma_usuario_id"] = "leo"
        self.assertFalse(self.m.aviso_no_sino())
        self.m.st.container.assert_called_with(key="m10_aviso")

    def test_registro(self):
        self.assertIn("Aguardando visualização", self.m.registro_html(self.item))
        self.item.update(visualizado_em="2026-12-23T12:00:00Z")
        html = self.m.registro_html(self.item)
        self.assertIn("Visualizado", html)
        self.assertIn("09:00", html)
        self.assertNotIn("Aguardando", html)
