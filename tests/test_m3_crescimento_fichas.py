"""Exercita a ordem real de reconhecimento e gravação do M3 sem acessar o banco."""
from copy import deepcopy
from pathlib import Path
from textwrap import dedent
from unittest import TestCase
from unittest.mock import Mock
from farol_recipientes_identidade import reconhecer_recipientes

FAROL = (Path(__file__).resolve().parents[1]/"pages/3_Farol_Operacional.py").read_text(encoding="utf8")
INICIO = FAROL.index("            recipientes_reconhecidos, recipientes_em_revisao =")
FIM = FAROL.index("            # Uma mesma ficha pode ter várias chaves", INICIO)
FLUXO = compile(dedent(FAROL[INICIO:FIM]),"continuidade_farol","exec")


def ordens(inicio, fim):
    return [f"{i}/2026-1" for i in range(inicio,fim+1)]


def grupo(**campos):
    return dict(chave="nova",municipio="Teresina",latitude=-5.1,longitude=-42.8,
                os=ordens(1,21),bairros="PEDRA MIUDA, PORTAL DA ALEGRIA") | campos


def vinculo(eid, inicio, fim):
    return dict(chave=f"{eid}-{fim}",evento_id=eid,municipio="TERESINA",
                latitude=-5.1,longitude=-42.8,os_origem=";".join(ordens(inicio,fim)))


class Crescimento(TestCase):
    def setUp(self):
        self.fichas={"1":dict(status="Concluído",finalizado="Sim",descricao="Relato",
                              data_finalizacao="25/12/2026 11:34",historico=["A","B"])}
        self.vinculos=[vinculo("1",1,5),vinculo("1",1,7)]

    def fluxo(self, contexto, propostas=None):
        gravar=Mock()
        visiveis={v["chave"]:v for v in self.vinculos}
        dados=dict(reconhecer_recipientes=reconhecer_recipientes,
            contextos_ativos_acomp={"C":contexto},todos_vinculos_acomp=self.vinculos,
            vinculos_acomp_visiveis=visiveis,fichas_acomp_visiveis=self.fichas,
            erro_acomp_visivel=None, recuperar_supabase_ativo=True,
            identificar_continuidades_automaticas=Mock(return_value=propostas or {}),
            continuar_vinculo_automaticamente=gravar,PODE_EDITAR_FAROL=True,
            historico_v2_ativo=True,data_consulta_v2=1,hoje_historico_v2=1)
        original=deepcopy((self.fichas,self.vinculos))
        exec(FLUXO,dados)
        self.assertEqual(original,(self.fichas,self.vinculos))
        return visiveis.get(contexto["chave"]),dados["recipientes_em_revisao"],gravar

    def test_sete_para_vinte_e_uma(self):
        atual,revisao,gravar=self.fluxo(grupo())
        self.assertEqual(atual["evento_id"],"1")
        self.assertTrue(atual["_recipiente_reconhecido"])
        self.assertFalse(revisao)
        gravar.assert_not_called()

    def test_centro_deslocado_por_crescimento(self):
        atual,_,_=self.fluxo(grupo(latitude=-5.11,os=ordens(1,60)))
        self.assertEqual(atual["evento_id"],"1")

    def test_sem_vinculo_por_evento_ou_cidade_diferente(self):
        for g in [grupo(municipio="Timon"),grupo(multiplos_municipios=True),
                  grupo(os=ordens(2,21),evento_os={"ev":ordens(1,21)}),
                  grupo(os=ordens(30,60))]:
            self.assertIsNone(self.fluxo(g)[0])

    def test_duas_fichas_bloqueiam_gravacao_da_maior(self):
        self.vinculos.append(vinculo("2",8,21))
        self.fichas["2"]=dict(status="Em Andamento")
        atual,revisao,gravar=self.fluxo(grupo(),{"C":dict(evento_id="2",chave_anterior="2-21")})
        self.assertIsNone(atual)
        self.assertIn("C",revisao)
        gravar.assert_not_called()

    def test_aberta_inequivoca_mantem_fluxo_existente(self):
        self.fichas["1"]=dict(status="Em Andamento")
        atual,revisao,gravar=self.fluxo(grupo(os=ordens(1,9)),{"C":dict(evento_id="1",chave_anterior="1-7")})
        self.assertFalse(revisao)
        gravar.assert_called_once()
        self.assertNotIn("_recipiente_reconhecido",atual)

    def test_chave_exata_preservada(self):
        atual,_,gravar=self.fluxo(grupo(chave="1-7",os=ordens(1,7)))
        self.assertEqual(atual,self.vinculos[-1])
        gravar.assert_not_called()
