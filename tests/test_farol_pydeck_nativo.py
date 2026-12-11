"""Testes puros dos mapas nativos WebGL do Farol no laboratório."""
import unittest
import json
from pathlib import Path

import pandas as pd
from shapely.geometry import shape

from farol_pydeck_nativo import (
    MapaDeckFarol, criar_mapa, criar_mapa_panorama_v2,
    _feicoes_bairro, _feicoes_evento, _posicionar_rotulos,
    _identificacoes_pocos, _lista_ativos, focar_concentracao,
)

ROOT = Path(__file__).resolve().parents[1]


def dados():
    os_df = pd.DataFrame([
        {
            "Nº da O.S": "A-1", "Matrícula": "123", "Cidade": "Teresina",
            "Bairro": "Centro", "Latitude": -5.09, "Longitude": -42.8,
            "Status OS": "Aberta", "Serviço Executado": "146005",
        },
        {
            "Nº da O.S": "A-2", "Matrícula": "456", "Cidade": "Teresina",
            "Bairro": "Centro", "Latitude": -5.0903, "Longitude": -42.8003,
            "Status OS": "Aberta", "Serviço Executado": "Falta de água",
        },
    ])
    concent = pd.DataFrame([{
        "ID_CONCENTRACAO": "THE C001", "LATITUDE": -5.09,
        "LONGITUDE": -42.8, "QTD_OS": 2,
        "QTD_MATRICULAS": 2, "BAIRROS": "CENTRO",
    }])
    pocos = pd.DataFrame([{
        "IDENTIFICACAO_ATIVO": "THE-001", "LATITUDE": -5.0899,
        "LONGITUDE": -42.8, "MUNICIPIO": "Teresina",
    }])
    loggers = pd.DataFrame([{
        "IDENTIFICACAO_ATIVO": "LOGGER-1", "LATITUDE": -5.0901,
        "LONGITUDE": -42.8001, "MUNICIPIO": "Teresina",
    }])
    bairro = [{
        "nome": "Centro", "municipio": "TERESINA",
        "poligonos": [
            [[-5.08, -42.81], [-5.08, -42.79],
             [-5.10, -42.79], [-5.10, -42.81]]
        ],
    }]
    evento = [{
        "evento": {"Status": "Em andamento", "Serviço": "Reparo de rede", "Protocolo": "X1"},
        "bairro": bairro[0], "categoria": "Em andamento", "cor": "#dc2626",
    }]
    return os_df, concent, pocos, loggers, bairro, evento


class TesteFarolNativo(unittest.TestCase):
    def test_panorama_pydeck_direto_nao_constroi_mapa_folium(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa_panorama_v2(
            concent, raio_m=750, bairros=bairros,
            eventos_mapeados=eventos, pontos_os=os_df,
        )
        self.assertTrue(mapa._farol_pydeck_nativo)
        self.assertIsInstance(mapa, MapaDeckFarol)
        self.assertEqual(len(mapa.pontos), 3)
        self.assertEqual(len(mapa.raios), 1)
        self.assertEqual(len(mapa.feicoes), 2)
        self.assertTrue(any("O.S. A-1" in p["titulo"] for p in mapa.pontos))
        self.assertTrue(any("THE C001" in p["titulo"] for p in mapa.pontos))
        deck_json = mapa.montar().to_json()
        self.assertIn("farol_nativo_pontos", deck_json)
        self.assertIn("farol_nativo_raios", deck_json)
        self.assertIn("farol_nativo_poligonos", deck_json)
        self.assertIn("THE C001", deck_json)

    def test_foco_de_concentracao_altera_apenas_vista_inicial(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
        )
        posicao_original = list(mapa.location)
        zoom_original = mapa.options.get("zoom")
        camadas_originais = list(mapa.pontos)
        self.assertTrue(focar_concentracao(mapa, concent, "THE C001", zoom=15))
        self.assertEqual(mapa.location, [-5.09, -42.8])
        self.assertEqual(mapa.options["zoom"], 15)
        self.assertEqual(mapa.pontos, camadas_originais)
        view = json.loads(mapa.montar().to_json())["initialViewState"]
        self.assertEqual(view["latitude"], -5.09)
        self.assertEqual(view["longitude"], -42.8)
        self.assertEqual(view["zoom"], 15)
        self.assertFalse(focar_concentracao(mapa, concent, "THE C999"))
        self.assertEqual(mapa.location, [-5.09, -42.8])
        self.assertEqual(mapa.options["zoom"], 15)
        self.assertFalse(focar_concentracao(mapa, concent, ""))
        self.assertEqual(mapa.pontos, camadas_originais)
        self.assertTrue(posicao_original or zoom_original is not None)

    def test_foco_recusa_coordenadas_invalidas(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
        )
        posicao = list(mapa.location)
        zoom = mapa.options.get("zoom")
        invalidas = pd.DataFrame([{
            "ID_CONCENTRACAO": "THE C001",
            "LATITUDE": float("nan"), "LONGITUDE": -42.8,
        }])
        self.assertFalse(focar_concentracao(mapa, invalidas, "THE C001"))
        self.assertEqual(mapa.location, posicao)
        self.assertEqual(mapa.options.get("zoom"), zoom)

    def test_detalhe_com_pocos_loggers_e_raio_os(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
            eventos_mapeados=eventos, rotulos_equipamentos=True,
            ponto_foco_operacional=os_df.iloc[0].to_dict(),
            raio_foco_operacional=800,
        )
        self.assertEqual(len(mapa.pontos), 6)
        self.assertEqual(len(mapa.raios), 2)
        self.assertEqual(len(mapa.rotulos), 2)
        self.assertEqual(mapa.location, [-5.09, -42.8])
        self.assertEqual(mapa.options["zoom"], 15)
        js = mapa.montar(ativas=set(mapa.camadas_disponiveis())).to_json()
        self.assertIn("TextLayer", js)
        self.assertIn("THE-001", js)
        self.assertIn("LOGGER-1", js)
        self.assertIn("Raio operacional", js)

    def test_raios_da_concentracao_e_os_tem_cores_distintas(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
            ponto_foco_operacional=os_df.iloc[0].to_dict(),
            raio_foco_operacional=750,
        )
        circulos = {item["grupo"]: item for item in mapa.raios}
        self.assertEqual(circulos["Concentrações"]["cor"][:3], [124, 58, 237])
        self.assertEqual(circulos["Raio da O.S."]["cor"][:3], [14, 165, 233])
        self.assertNotEqual(
            circulos["Concentrações"]["preenchimento"],
            circulos["Raio da O.S."]["preenchimento"],
        )
        camada = next(
            x for x in json.loads(mapa.montar(
                ativas={"O.S.", "Concentrações", "Raio da O.S."}
            ).to_json())["layers"] if x.get("id") == "farol_nativo_raios"
        )
        self.assertEqual(camada["getFillColor"], "@@=preenchimento")
        self.assertEqual(camada["getLineColor"], "@@=cor")
        self.assertEqual(len(camada["data"]), 2)

    def test_mapa_continuo_adota_o_mesmo_estilo_do_raio_da_os(self):
        laboratorio = (ROOT / "laboratorio" / "farol_pydeck_m3_completo.py").read_text("utf-8")
        self.assertIn('"cor": COR_RAIO_OS, "preenchimento": FUNDO_RAIO_OS', laboratorio)
        self.assertIn('"grupo": "Raio da O.S."', laboratorio)

    def test_rotulos_reduzem_tamanho_em_zoom_distante(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
            rotulos_equipamentos=True,
        )
        js = mapa.montar(ativas=set(mapa.camadas_disponiveis())).to_json()
        # PyDeck serializa accessors como expressões @@= em JSON.
        camada = next(x for x in json.loads(js)["layers"] if x["@@type"] == "TextLayer")
        self.assertEqual(camada["sizeUnits"], "meters")
        self.assertEqual(camada["sizeMaxPixels"], 12)
        self.assertEqual(camada["getBackgroundColor"], "@@=cor_rotulo")
        self.assertEqual(camada["getTextAnchor"], "@@=ancora_rotulo")
        self.assertEqual(camada["getAlignmentBaseline"], "center")

    def test_rotulos_alinhados_junto_aos_pinos(self):
        # O primeiro rótulo deve começar 3 px depois da borda do ícone,
        # e não dezenas de pixels acima ou abaixo do marcador.
        pontos = [
            {"latitude": -5.0900, "longitude": -42.8000,
             "rotulo": "PL-THE-PC0316"},
            {"latitude": -5.0910, "longitude": -42.8010,
             "rotulo": "FFDE1A"},
        ]
        rotulos = _posicionar_rotulos(pontos)
        self.assertEqual(len(rotulos), 2)
        for rotulo in rotulos:
            self.assertEqual(rotulo["ancora_rotulo"], "start")
            self.assertEqual(rotulo["offset_rotulo"], [18, -14])

    def test_rotulos_proximos_sem_deslocamento_excessivo(self):
        # Para equipamentos muito próximos, alternar o lado da etiqueta
        # ou omitir o excesso, mas não enviar texto para longe do ícone.
        pontos = [
            {"latitude": -5.0900, "longitude": -42.8000,
             "rotulo": "PL-THE-PC0169"},
            {"latitude": -5.0900, "longitude": -42.80007,
             "rotulo": "PL-THE-PC0032"},
            {"latitude": -5.0900, "longitude": -42.80014,
             "rotulo": "FFDE1A"},
        ]
        rotulos = _posicionar_rotulos(pontos)
        self.assertTrue(rotulos)
        self.assertLessEqual(len(rotulos), len(pontos))
        for rotulo in rotulos:
            dx, dy = rotulo["offset_rotulo"]
            self.assertLessEqual(abs(dx), 18)
            self.assertLessEqual(abs(dy), 42)
            self.assertIn(rotulo["ancora_rotulo"], {"start", "end", "middle"})

    def test_coordenada_remota_nao_afasta_enquadramento(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        os_df.loc[2] = {
            "Nº da O.S": "COORD-INCORRETA", "Matrícula": "789",
            "Cidade": "Teresina", "Bairro": "Centro",
            "Latitude": 40.0, "Longitude": -73.0,
            "Status OS": "Aberta", "Serviço Executado": "Falta de água",
        }
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
            rotulos_equipamentos=True,
        )
        self.assertAlmostEqual(mapa.location[0], -5.09, delta=.05)
        self.assertAlmostEqual(mapa.location[1], -42.80, delta=.05)
        self.assertGreater(mapa.options["zoom"], 10)
        self.assertTrue(any(
            p.get("latitude") == 40.0 for p in mapa.pontos
        ), "O filtro do enquadramento não deve apagar a O.S. do mapa")

    def test_controle_de_camadas_nativo(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
            eventos_mapeados=eventos, rotulos_equipamentos=True,
        )
        camadas = mapa.camadas_disponiveis()
        for nome in ("O.S.", "Concentrações", "Poço / Ativo", "Logger",
                     "Limites dos bairros", "Eventos de desabastecimento",
                     "Rótulos de ativos e loggers"):
            self.assertIn(nome, camadas)
        somente_os = mapa.montar(ativas={"O.S."}).to_json()
        self.assertIn("farol_nativo_pontos", somente_os)
        self.assertNotIn("farol_nativo_poligonos", somente_os)
        self.assertNotIn("farol_nativo_raios", somente_os)
        self.assertNotIn("TextLayer", somente_os)

    def test_equipamentos_prioritarios_e_camadas_gerais_independentes(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        # Segunda O.S. longe da concentração, com raio operacional próprio.
        os_df.loc[1, ["Latitude", "Longitude"]] = [-5.12, -42.8]
        for df, prefixo in ((pocos, "POCO"), (loggers, "LOGGER")):
            df.loc[1] = {"IDENTIFICACAO_ATIVO": prefixo + "-RAIO-OS",
                         "LATITUDE": -5.121, "LONGITUDE": -42.8}
            df.loc[2] = {"IDENTIFICACAO_ATIVO": prefixo + "-DISTANTE",
                         "LATITUDE": -5.20, "LONGITUDE": -42.8}
        mapa = criar_mapa(bairros, os_df, pocos, loggers, concent,
                          pd.DataFrame(), rotulos_equipamentos=True)
        padrao = mapa.montar().to_json()
        self.assertIn("THE-001", padrao)
        self.assertIn("LOGGER-1", padrao)
        self.assertNotIn("RAIO-OS", padrao)
        self.assertNotIn("DISTANTE", padrao)
        somente_loggers = mapa.montar({"O.S.", "Concentrações", "Logger"}).to_json()
        self.assertIn("LOGGER-DISTANTE", somente_loggers)
        self.assertNotIn("POCO-DISTANTE", somente_loggers)
        mapa_foco = criar_mapa(
            bairros, os_df, pocos, loggers, concent, pd.DataFrame(),
            rotulos_equipamentos=True,
            ponto_foco_operacional=os_df.iloc[1].to_dict(),
            raio_foco_operacional=750,
        )
        foco = mapa_foco.montar().to_json()
        self.assertIn("POCO-RAIO-OS", foco)
        self.assertIn("LOGGER-RAIO-OS", foco)
        self.assertNotIn("DISTANTE", foco)
        fechado = mapa_foco.montar({"O.S.", "Concentrações"}).to_json()
        self.assertNotIn("RAIO-OS", fechado)
        todos = mapa_foco.montar(set(mapa_foco.camadas_disponiveis())).to_json()
        self.assertIn("POCO-DISTANTE", todos)
        self.assertIn("LOGGER-DISTANTE", todos)

    def test_fit_bounds_preserva_compatibilidade_do_m3(self):
        mapa = MapaDeckFarol()
        mapa.fit_bounds([[-5.10, -42.81], [-5.08, -42.79]], max_zoom=15)
        self.assertAlmostEqual(mapa.location[0], -5.09)
        self.assertAlmostEqual(mapa.location[1], -42.8)
        self.assertLessEqual(mapa.options["zoom"], 15)

    def test_tooltip_evento_exibe_inicio_e_termino_previsto(self):
        evento = [{
            "evento": {
                "Status": "Pendente",
                "Serviço": "Manutenção Mecânica",
                "Início": "10/12/2026 08:15",
                "Prev. Término": "10/12/2026 12:30",
                "Protocolo": "",
                "Código do Ativo": "Ativo Não informado",
            },
            "bairro": {
                "nome": "Vale do Gavião",
                "poligonos": [[
                    [-5.0, -42.0], [-5.0, -42.1],
                    [-5.1, -42.1], [-5.1, -42.0],
                ]],
            },
            "categoria": "Pendente",
            "cor": "#FDE68A",
        }]
        propriedades = _feicoes_evento(evento)[0]["properties"]
        detalhe = propriedades["detalhe"]
        self.assertIn("Início: 10/12/2026 08:15", detalhe)
        self.assertIn("Término previsto: 10/12/2026 12:30", detalhe)
        self.assertNotIn("Protocolo:", detalhe)
        self.assertNotIn("Ativo:", detalhe)

    def test_tooltip_evento_preserva_protocolo_e_ativo_quando_informados(self):
        evento = [{
            "evento": {
                "Status": "Em andamento",
                "Início": "10/12/2026 08:15",
                "Prev. Término": "10/12/2026 12:30",
                "Protocolo": "PR-12345",
                "Código do Ativo": "PL-THE-PC0356",
            },
            "bairro": {
                "nome": "Vale do Gavião",
                "poligonos": [[
                    [-5.0, -42.0], [-5.0, -42.1],
                    [-5.1, -42.1], [-5.1, -42.0],
                ]],
            },
            "categoria": "Em andamento",
            "cor": "#dc2626",
        }]
        propriedades = _feicoes_evento(evento)[0]["properties"]
        detalhe = propriedades["detalhe"]
        self.assertIn("Início: 10/12/2026 08:15", detalhe)
        self.assertIn("Término previsto: 10/12/2026 12:30", detalhe)
        self.assertIn("Protocolo: PR-12345", detalhe)
        self.assertIn("Ativo: PL-THE-PC0356", detalhe)

    def test_bairros_contiguos_do_mesmo_evento_sao_dissolvidos_no_pydeck(self):
        evento = {
            "Status": "Em andamento",
            "Serviço": "Manutenção de rede",
            "Início": "10/12/2026 08:00",
            "Prev. Término": "10/12/2026 14:00",
        }
        poligono_oeste = [
            [-5.00, -42.01], [-5.00, -42.00],
            [-5.01, -42.00], [-5.01, -42.01],
        ]
        poligono_leste = [
            [-5.00, -42.02], [-5.00, -42.01],
            [-5.01, -42.01], [-5.01, -42.02],
        ]
        itens = [
            {
                "chave_evento_mapa": "EVT-100",
                "evento": evento, "categoria": "Em andamento",
                "cor": "#dc2626", "nome_area_evento": "Bairro Oeste",
                "bairro": {"nome": "Bairro Oeste", "poligonos": [poligono_oeste]},
            },
            {
                "chave_evento_mapa": "EVT-100",
                "evento": evento, "categoria": "Em andamento",
                "cor": "#dc2626", "nome_area_evento": "Bairro Leste",
                "bairro": {"nome": "Bairro Leste", "poligonos": [poligono_leste]},
            },
        ]

        feicoes = _feicoes_evento(itens)
        self.assertEqual(len(feicoes), 1)
        self.assertEqual(feicoes[0]["geometry"]["type"], "Polygon")
        geometria = shape(feicoes[0]["geometry"])
        self.assertAlmostEqual(geometria.area, 0.0002, places=8)
        self.assertEqual(
            feicoes[0]["properties"]["areas_impactadas"],
            ["Bairro Leste", "Bairro Oeste"],
        )
        self.assertIn("Áreas afetadas: Bairro Leste, Bairro Oeste",
                      feicoes[0]["properties"]["detalhe"])

    def test_bairros_desconectados_do_mesmo_evento_ficam_em_uma_unica_feicao(self):
        evento = {"Status": "Pendente", "Serviço": "Reparo"}
        poligonos = [
            [[-5.00, -42.00], [-5.00, -42.01],
             [-5.01, -42.01], [-5.01, -42.00]],
            [[-5.00, -42.05], [-5.00, -42.06],
             [-5.01, -42.06], [-5.01, -42.05]],
        ]
        itens = [
            {
                "chave_evento_mapa": "EVT-200",
                "evento": evento, "categoria": "Pendente", "cor": "#FDE68A",
                "nome_area_evento": nome,
                "bairro": {"nome": nome, "poligonos": [poligono]},
            }
            for nome, poligono in zip(("Bairro A", "Bairro B"), poligonos)
        ]

        feicoes = _feicoes_evento(itens)
        self.assertEqual(len(feicoes), 1)
        self.assertEqual(feicoes[0]["geometry"]["type"], "MultiPolygon")
        self.assertEqual(len(feicoes[0]["geometry"]["coordinates"]), 2)

    def test_eventos_diferentes_nao_sao_unificados_mesmo_com_areas_contiguas(self):
        poligonos = [
            [[-5.00, -42.01], [-5.00, -42.00],
             [-5.01, -42.00], [-5.01, -42.01]],
            [[-5.00, -42.02], [-5.00, -42.01],
             [-5.01, -42.01], [-5.01, -42.02]],
        ]
        itens = [
            {
                "chave_evento_mapa": chave,
                "evento": {"Status": "Em andamento", "Serviço": f"Serviço {chave}"},
                "categoria": "Em andamento", "cor": "#dc2626",
                "nome_area_evento": nome,
                "bairro": {"nome": nome, "poligonos": [poligono]},
            }
            for chave, nome, poligono in zip(
                ("EVT-1", "EVT-2"), ("Bairro 1", "Bairro 2"), poligonos
            )
        ]

        feicoes = _feicoes_evento(itens)
        self.assertEqual(len(feicoes), 2)
        self.assertTrue(all(f["geometry"]["type"] == "Polygon" for f in feicoes))

    def test_tooltip_pydeck_tem_largura_limitada_e_quebra_de_linha(self):
        os_df, concent, pocos, loggers, bairros, eventos = dados()
        mapa = criar_mapa_panorama_v2(
            concent, raio_m=750, bairros=bairros,
            eventos_mapeados=eventos, pontos_os=os_df,
        )
        deck = json.loads(mapa.montar().to_json())
        tooltip = deck["tooltip"]
        estilo = tooltip["style"]

        self.assertEqual(estilo["maxWidth"], "360px")
        self.assertEqual(estilo["whiteSpace"], "normal")
        self.assertEqual(estilo["overflowWrap"], "anywhere")
        self.assertEqual(estilo["wordBreak"], "break-word")
        self.assertIn("max-width:360px", tooltip["html"])
        self.assertIn("white-space:normal", tooltip["html"])
        self.assertIn("{detalhe}", tooltip["html"])

    def test_logger_nao_herda_identificacao_da_planta_proxima(self):
        pocos = pd.DataFrame([{
            "IDENTIFICACAO_ATIVO": "PL-API-PCO4903",
            "NOME_POCO": "POÇO 01",
        }])
        loggers = pd.DataFrame([
            {
                "ID_LOGGER": "",
                "IDENTIFICACAO_ATIVO": "PL-API-PCO4903",
                "ENDERECO": "Local de instalação na planta",
                "MUNICIPIO": "RIBEIRO GONÇALVES",
                "LATITUDE": -7.55,
                "LONGITUDE": -44.10,
            },
            {
                "ID_LOGGER": "",
                "IDENTIFICACAO_ATIVO": "FFCDC3",
                "ENDERECO": "Residência",
                "MUNICIPIO": "COCAL DOS ALVES",
                "LATITUDE": -3.63,
                "LONGITUDE": -41.46,
            },
        ])

        registros = _lista_ativos(
            loggers, "Logger",
            identificacoes_pocos=_identificacoes_pocos(pocos),
        )

        self.assertEqual(registros[0]["rotulo"], "Logger")
        self.assertNotEqual(registros[0]["rotulo"], "PL-API-PCO4903")
        self.assertIn("PL-API-PCO4903", registros[0]["detalhe"])
        self.assertEqual(registros[1]["rotulo"], "FFCDC3")

    def test_logger_usa_id_proprio_quando_disponivel_mesmo_se_ativo_for_planta(self):
        pocos = pd.DataFrame([{
            "IDENTIFICACAO_ATIVO": "PL-API-ETA0019",
            "NOME_POCO": "ETA 0019",
        }])
        loggers = pd.DataFrame([{
            "ID_LOGGER": "LOGGER-742",
            "IDENTIFICACAO_ATIVO": "PL-API-ETA0019",
            "ENDERECO": "Estação de tratamento",
            "MUNICIPIO": "FLORIANO",
            "LATITUDE": -6.77,
            "LONGITUDE": -43.02,
        }])

        registro = _lista_ativos(
            loggers, "Logger",
            identificacoes_pocos=_identificacoes_pocos(pocos),
        )[0]

        self.assertEqual(registro["rotulo"], "LOGGER-742")
        self.assertIn("associado ao ativo PL-API-ETA0019", registro["titulo"])

    def test_eventos_finalizados_nao_entram_em_camada(self):
        *_, bairros, eventos = dados()
        self.assertEqual(len(_feicoes_bairro(bairros)), 1)
        self.assertEqual(len(_feicoes_evento(eventos)), 1)
        eventos[0]["evento"]["Status"] = "Finalizado"
        self.assertEqual(len(_feicoes_evento(eventos)), 0)

    def test_google_e_supabase_permanecem_exclusivos_do_modulo_3(self):
        src = (ROOT / "farol_pydeck_nativo.py").read_text("utf-8")
        clone = (ROOT / "laboratorio" / "farol_pydeck_m3_completo.py").read_text("utf-8")
        adaptador = (ROOT / "farol_pydeck_compat.py").read_text("utf-8")
        self.assertNotIn("import folium", src)
        self.assertNotIn("supabase", src.lower())
        self.assertIn("criar_mapa = criar_mapa_nativo_pydeck", clone)
        self.assertIn("criar_mapa_panorama_v2 = criar_panorama_nativo_pydeck", clone)
        self.assertIn('if getattr(mapa, "_farol_pydeck_nativo", False)', adaptador)


if __name__ == "__main__":
    unittest.main()
