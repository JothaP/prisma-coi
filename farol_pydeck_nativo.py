"""Mapas nativos PyDeck do Farol de teste: não instanciam Leaflet/Folium.

O Farol de produção continua com Folium. Somente o laboratório substitui
criar_mapa e criar_mapa_panorama_v2 por estas funções mantendo suas assinaturas.
A geração de PDF continua usando o pipeline de imagens original.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import pandas as pd
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
import pydeck as pdk

from farol_pydeck_compat import estilo_mapa_territorial
from farol_pydeck_nucleo_teste import coordenada_valida
from farol_v3_nucleo_teste import distancia_m
from farol_pydeck_estilos import CORES, icone_svg


RAIO_PADRAO = 750

# Identidade visual dos círculos: concentração roxa; O.S. individual ciano.
COR_RAIO_CONCENTRACAO = [124, 58, 237, 215]
FUNDO_RAIO_CONCENTRACAO = [124, 58, 237, 18]
COR_RAIO_OS = [14, 165, 233, 245]  # #0EA5E9
FUNDO_RAIO_OS = [14, 165, 233, 30]



def _coord(row, campo_lat="Latitude", campo_lon="Longitude"):
    lat = coordenada_valida(row.get(campo_lat, ""), latitude=True)
    lon = coordenada_valida(row.get(campo_lon, ""), latitude=False)
    if lat is None or lon is None:
        return None
    return float(lat), float(lon)


def _cor_rgba(valor, alpha=190):
    if isinstance(valor, str):
        valor = valor.lower().strip()
        nomes = {
            "red": "#dc2626", "yellow": "#eab308", "green": "#16a34a",
            "purple": "#7c3aed", "gray": "#64748b", "grey": "#64748b",
        }
        valor = nomes.get(valor, valor)
        if re.fullmatch(r"#[0-9a-f]{6}", valor):
            return [int(valor[i:i + 2], 16) for i in (1, 3, 5)] + [alpha]
    return [104, 116, 139, alpha]


def _geometria_aneis(aneis):
    try:
        if not aneis:
            return []
        # Uma geometria = lista de aneis, cada anel = lista de [lat,lon].
        if isinstance(aneis[0][0], (int, float)):
            aneis = [aneis]
        saida = []
        for anel in aneis:
            linha = [[float(lon), float(lat)] for lat, lon in anel]
            if len(linha) >= 3:
                if linha[0] != linha[-1]:
                    linha.append(linha[0])
                saida.append(linha)
        return saida
    except (ValueError, TypeError, IndexError):
        return []


def _feicoes_bairro(bairros):
    saida = []
    for b in bairros or []:
        geometrias = b.get("aneis_mapa") or [
            [pol] for pol in b.get("poligonos_mapa", b.get("poligonos", []))
        ]
        for aneis in geometrias:
            coords = _geometria_aneis(aneis)
            if coords:
                saida.append({
                    "type": "Feature",
                    "properties": {
                        "titulo": str(b.get("nome", "Bairro")),
                        "grupo": "Limites dos bairros",
                        "detalhe": f"{b.get('tipo_area', 'Bairro')} · {b.get('municipio', '')}",
                        "cor": [100, 116, 139, 175],
                        "preenchimento": [100, 116, 139, 0],
                    },
                    "geometry": {"type": "Polygon", "coordinates": coords},
                })
    return saida


def _valor_exibicao_evento(valor):
    """Normaliza campos opcionais do evento para exibição no tooltip."""
    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (TypeError, ValueError):
        pass

    if hasattr(valor, "strftime"):
        try:
            return valor.strftime("%d/%m/%Y %H:%M")
        except (TypeError, ValueError):
            pass

    texto = str(valor).strip()
    chave = re.sub(r"\s+", " ", texto).casefold()
    ausentes = {
        "", "nan", "nat", "none", "null", "—", "-", "n/a",
        "não informado", "nao informado", "não informada", "nao informada",
        "ativo não informado", "ativo nao informado",
    }
    return "" if chave in ausentes else texto


def _feicoes_evento(eventos):
    """Dissolve no PyDeck os bairros pertencentes ao mesmo registro de evento."""
    grupos = {}
    for indice_item, item in enumerate(eventos or []):
        b = item.get("bairro") or {}
        e = item.get("evento") or {}
        # Eventos finalizados não são desenhados no mapa atual.
        status = str(e.get("Status", "")).casefold()
        categoria = str(item.get("categoria", "")).casefold()
        if ("finaliz" in status or "conclu" in status
                or "finaliz" in categoria or "conclu" in categoria):
            continue

        # A página atribui a mesma chave a todos os bairros da mesma linha
        # da aba EVENTOS. Itens avulsos (por exemplo, em testes) não se fundem.
        chave_evento = item.get("chave_evento_mapa")
        chave_grupo = (
            ("evento", str(chave_evento))
            if chave_evento is not None and str(chave_evento).strip()
            else ("item", indice_item)
        )
        grupo = grupos.setdefault(chave_grupo, {
            "evento": e,
            "categoria": item.get("categoria", "Em acompanhamento"),
            "cor_original": item.get("cor", "red"),
            "areas": set(),
            "geometrias": [],
        })
        nome_area = str(
            item.get("nome_area_evento")
            or b.get("nome")
            or ""
        ).strip()
        if nome_area:
            grupo["areas"].add(nome_area)

        geometrias = b.get("aneis_mapa") or [
            [pol] for pol in b.get("poligonos_mapa", b.get("poligonos", []))
        ]
        for aneis in geometrias:
            coords = _geometria_aneis(aneis)
            if not coords:
                continue
            try:
                poligono = shape({"type": "Polygon", "coordinates": coords})
                if not poligono.is_valid:
                    poligono = poligono.buffer(0)
                if not poligono.is_empty:
                    if poligono.geom_type == "Polygon":
                        grupo["geometrias"].append(poligono)
                    elif poligono.geom_type == "MultiPolygon":
                        grupo["geometrias"].extend(list(poligono.geoms))
            except Exception:
                # Uma geometria defeituosa não deve interromper o mapa inteiro.
                continue

    saida = []
    for grupo in grupos.values():
        geometrias = grupo["geometrias"]
        if not geometrias:
            continue
        evento = grupo["evento"]
        categoria = str(grupo["categoria"] or "Em acompanhamento")
        cor = _cor_rgba(grupo["cor_original"])
        nomes_areas = sorted(grupo["areas"], key=str.casefold)
        servico = _valor_exibicao_evento(evento.get("Serviço"))
        if len(nomes_areas) > 1:
            titulo = f"Evento: {len(nomes_areas)} áreas"
            if servico:
                titulo += f" — {servico}"
            texto_areas = "Áreas afetadas: " + ", ".join(nomes_areas)
        else:
            titulo = f"Evento: {nomes_areas[0] if nomes_areas else 'Área impactada'}"
            if servico:
                titulo += f" — {servico}"
            texto_areas = ""

        inicio = _valor_exibicao_evento(evento.get("Início"))
        termino_previsto = _valor_exibicao_evento(evento.get("Prev. Término"))
        protocolo = _valor_exibicao_evento(evento.get("Protocolo"))
        ativo = _valor_exibicao_evento(evento.get("Código do Ativo"))
        partes_detalhe = [parte for parte in (texto_areas, categoria) if parte]
        if inicio:
            partes_detalhe.append(f"Início: {inicio}")
        if termino_previsto:
            partes_detalhe.append(f"Término previsto: {termino_previsto}")
        if protocolo:
            partes_detalhe.append(f"Protocolo: {protocolo}")
        if ativo:
            partes_detalhe.append(f"Ativo: {ativo}")
        detalhe_evento = " · ".join(partes_detalhe)

        propriedades = {
            "titulo": titulo,
            "grupo": "Eventos de desabastecimento",
            "detalhe": detalhe_evento,
            "categoria": categoria,
            "cor": cor,
            "preenchimento": cor[:3] + [55],
            "protocolo": str(evento.get("Protocolo", "")),
            "codigo_ativo": str(evento.get("Código do Ativo", "")),
            "areas_impactadas": nomes_areas,
        }
        try:
            geometria_unificada = unary_union(geometrias)
            if geometria_unificada.is_empty:
                continue
            if geometria_unificada.geom_type == "GeometryCollection":
                partes = [
                    parte for parte in geometria_unificada.geoms
                    if parte.geom_type in {"Polygon", "MultiPolygon"}
                ]
                if not partes:
                    continue
                geometria_unificada = unary_union(partes)
            if geometria_unificada.geom_type not in {"Polygon", "MultiPolygon"}:
                continue
            saida.append({
                "type": "Feature",
                "properties": propriedades,
                "geometry": mapping(geometria_unificada),
            })
        except Exception:
            # Fallback conservador: se uma união falhar, ainda exibe os
            # polígonos originais como feições do mesmo evento no PyDeck.
            for poligono in geometrias:
                saida.append({
                    "type": "Feature",
                    "properties": propriedades,
                    "geometry": mapping(poligono),
                })
    return saida


def _lista_os(df):
    registros = []
    if df is None or df.empty:
        return registros
    for row in df.to_dict("records"):
        p = _coord(row)
        if p is None:
            continue
        servico = str(row.get("Serviço Executado", "") or "")
        informacao = bool(re.search(r"(?<!\d)146005(?!\d)", servico))
        registros.append({
            "latitude": p[0], "longitude": p[1],
            "titulo": "O.S. " + str(row.get("Nº da O.S", "") or "—") + " — selecionar",
            "grupo": str(row.get("Cidade", "")) + " · " + str(row.get("Bairro", "")),
            "detalhe": f"Matrícula: {row.get('Matrícula', '—')} · {row.get('Status OS','')} · {servico}",
            "numero_os": str(row.get("Nº da O.S", "") or ""),
            "matricula": str(row.get("Matrícula", "") or ""),
            "cidade": str(row.get("Cidade", "") or ""),
            "bairro": str(row.get("Bairro", "") or ""),
            "status_os": str(row.get("Status OS", "") or ""),
            "servico": servico,
            "cor": [242, 140, 40, 215] if informacao else [22, 119, 210, 215],
            "camada": "O.S.",
        })
    return registros


def _identificacoes_pocos(df):
    """Conjunto de códigos e nomes de plantas para evitar rótulos cruzados."""
    if df is None or df.empty:
        return set()
    identificacoes = set()
    for registro in df.to_dict("records"):
        for campo in ("IDENTIFICACAO_ATIVO", "NOME_POCO"):
            valor = str(registro.get(campo, "") or "").strip()
            if valor:
                identificacoes.add(valor.casefold())
    return identificacoes


def _lista_ativos(df, tipo, identificacoes_pocos=None):
    registros = []
    if df is None or df.empty:
        return registros
    identificacoes_pocos = identificacoes_pocos or set()
    for r in df.to_dict("records"):
        p = _coord(r, "LATITUDE", "LONGITUDE")
        if p is None:
            continue
        nome = str(r.get("IDENTIFICACAO_ATIVO", "") or r.get("NOME_POCO", "")).strip()
        rotulo = nome
        titulo = f"{tipo}: {nome}"
        detalhe = str(r.get("ENDERECO", r.get("NOME_POCO", "")) or "")
        if tipo == "Logger" and nome and nome.casefold() in identificacoes_pocos:
            # Alguns registros de logger reaproveitam o código da planta em
            # IDENTIFICACAO_ATIVO. Não apresentar esse código como se fosse
            # o identificador do logger; usar ID_LOGGER se houver, ou a
            # identificação genérica "Logger" quando não houver.
            id_logger = str(r.get("ID_LOGGER", "") or "").strip()
            rotulo = id_logger or "Logger"
            titulo = (
                f"Logger: {rotulo} · associado ao ativo {nome}"
                if id_logger else f"Logger associado ao ativo {nome}"
            )
            detalhe = (
                f"Ativo associado: {nome}"
                + (f" · {detalhe}" if detalhe else "")
            )
        registros.append({
            "latitude": p[0], "longitude": p[1],
            "titulo": titulo,
            "grupo": str(r.get("MUNICIPIO", "")),
            "detalhe": detalhe,
            "rotulo": rotulo,
            "identificacao": rotulo,
            "icone": icone_svg("poco" if tipo == "Poço / Ativo" else "logger"),
            "cor_rotulo": _cor_rgba(
                CORES["poco" if tipo == "Poço / Ativo" else "logger"], 255
            ),
            "cor": [35, 144, 194, 230] if tipo == "Poço / Ativo"
                   else [234, 148, 30, 230],
            "camada": tipo,
        })
    return registros


def _lista_concentracoes(df, raio, *, principal=True):
    pontos, circulos = [], []
    if df is None or df.empty:
        return pontos, circulos
    for r in df.to_dict("records"):
        try:
            lat, lon = float(r["LATITUDE"]), float(r["LONGITUDE"])
            n = int(r.get("QTD_OS", 0))
        except (ValueError, TypeError, KeyError):
            continue
        if not math.isfinite(lat) or not math.isfinite(lon):
            continue
        titulo = str(r.get("ID_CONCENTRACAO", "Concentração"))
        if principal:
            circulos.append({
                "latitude": lat, "longitude": lon, "radius": float(raio),
                "cor": COR_RAIO_CONCENTRACAO,
                "preenchimento": FUNDO_RAIO_CONCENTRACAO,
                "grupo": "Concentrações",
                "titulo": titulo,
            })
        pontos.append({
            "latitude": lat, "longitude": lon,
            "titulo": f"{titulo} — Abrir concentração",
            "grupo": f"{n} O.S. · {r.get('BAIRROS','')}",
            "detalhe": f"{r.get('QTD_MATRICULAS', '')} matrículas",
            "codigo_concentracao": titulo,
            "qtd_os": n,
            "qtd_matriculas": int(r.get("QTD_MATRICULAS", 0) or 0),
            "bairros": str(r.get("BAIRROS", "")),
            "rotulo": titulo,
            "icone": icone_svg("concentracao"),
            "cor": [117, 39, 183, 244],
            "camada": "Concentrações" if principal else "Outras concentrações",
        })
    return pontos, circulos


def _equipamento_em_raio(ponto, circulos):
    """Testa a inclusão no raio geográfico real, sem usar o zoom do mapa."""
    lat, lon = ponto["latitude"], ponto["longitude"]
    for circulo in circulos:
        centro_lat = circulo["latitude"]
        centro_lon = circulo["longitude"]
        raio = circulo["radius"]
        # Pré-filtro barato por latitude; Haversine apenas nos candidatos.
        if abs(lat - centro_lat) > raio / 110000:
            continue
        if distancia_m(lat, lon, centro_lat, centro_lon) <= raio:
            return True
    return False


def _posicionar_rotulos(rotulos, zoom_referencia=15):
    """Coloca pequenas etiquetas junto aos ícones, sem sobrepor os vizinhos.

    TextLayer usa a coordenada geográfica do *pino*, não uma posição
    cartográfica artificial. O deslocamento lateral é só o necessário para
    liberar a borda do ícone (aprox. 3 px). Etiquetas sem espaço próximo
    são omitidas, em vez de ficarem soltas longe do equipamento.
    """
    escala = 512 * (2 ** zoom_referencia)
    celula = 64
    grade_pinos, grade_rotulos = {}, {}

    def projetar(p):
        lat = max(-85.05112878, min(85.05112878, p["latitude"]))
        x = (p["longitude"] + 180) / 360 * escala
        y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * escala
        return x, y

    def celulas(ret):
        x1, y1, x2, y2 = ret
        return [(i, j)
                for i in range(math.floor(x1 / celula), math.floor(x2 / celula) + 1)
                for j in range(math.floor(y1 / celula), math.floor(y2 / celula) + 1)]

    def reservar(grade, ret, indice=None):
        for chave in celulas(ret):
            grade.setdefault(chave, []).append((ret, indice))

    def colide(ret, grade, ignorar_indice=None, origem=None):
        x1, y1, x2, y2 = ret
        for chave in celulas(ret):
            for ((bx1, by1, bx2, by2), indice) in grade.get(chave, ()):
                if indice == ignorar_indice:
                    continue
                # Equipamentos exatamente sobrepostos são um único conjunto
                # visual de pinos; ainda podem ter etiquetas opostas.
                if origem is not None and abs((bx1 + bx2) / 2 - origem[0]) < 1.5 \
                        and abs(by2 - 2 - origem[1]) < 1.5:
                    continue
                if x1 < bx2 and x2 > bx1 and y1 < by2 and y2 > by1:
                    return True
        return False

    pontos = [(i, p, *projetar(p)) for i, p in enumerate(rotulos)
              if str(p.get("rotulo", "")).strip()]
    # O ícone é ancorado na ponta inferior (28 px de altura aproximadamente).
    # Rótulos devem evitar pinos vizinhos, mas não o pino a que pertencem.
    for i, _, x, y in pontos:
        reservar(grade_pinos, (x - 15, y - 30, x + 15, y + 2), i)

    saida = []
    for i, p, x, y in pontos:
        largura = max(35, len(str(p["rotulo"])) * 7 + 12)
        meia_altura = 9
        # As primeiras opções ficam imediatamente ao lado do símbolo,
        # centralizadas no corpo do pin. Só então tentamos acima/abaixo.
        opcoes = (
            ("start", 18, -14), ("end", -18, -14),
            ("start", 18, -26), ("end", -18, -26),
            ("middle", 0, -42), ("middle", 0, 15),
        )
        for ancora, dx, dy in opcoes:
            if ancora == "start":
                x1, x2 = x + dx, x + dx + largura
            elif ancora == "end":
                x1, x2 = x + dx - largura, x + dx
            else:
                x1, x2 = x - largura / 2, x + largura / 2
            ret = (x1, y + dy - meia_altura, x2, y + dy + meia_altura)
            if colide(ret, grade_rotulos) or colide(
                ret, grade_pinos, ignorar_indice=i, origem=(x, y)
            ):
                continue
            reservar(grade_rotulos, ret, i)
            saida.append({
                **p, "offset_rotulo": [dx, dy], "ancora_rotulo": ancora,
            })
            break
    return saida

@dataclass
class MapaDeckFarol:
    """Objeto compatível com mapa.location, mapa.options e mapa.fit_bounds."""
    pontos: list = field(default_factory=list)
    raios: list = field(default_factory=list)
    feicoes: list = field(default_factory=list)
    rotulos: list = field(default_factory=list)
    location: list = field(default_factory=lambda: [-5.09, -42.80])
    options: dict = field(default_factory=lambda: {"zoom": 12})
    bounds: list | None = None
    _farol_pydeck_nativo: bool = True

    def fit_bounds(self, limites, padding=(25, 25), max_zoom=15):
        del padding
        if limites:
            lat = [float(p[0]) for p in limites]
            lon = [float(p[1]) for p in limites]
            if all(math.isfinite(v) for v in lat + lon):
                self.bounds = [[min(lat), min(lon)], [max(lat), max(lon)]]
                self.location = [(min(lat) + max(lat)) / 2, (min(lon) + max(lon)) / 2]
                extensao = max(
                    max(lat) - min(lat),
                    (max(lon) - min(lon)) * max(.2, math.cos(math.radians(self.location[0])))
                )
                self.options["zoom"] = max(2, min(float(max_zoom), math.log2(320 / max(extensao, .0005))))
        return self

    def camadas_disponiveis(self):
        """Camadas próprias do Farol, controladas sem reconstruir Folium."""
        nomes = (
            {p.get("camada", "") for p in self.pontos}
            | {r.get("grupo", "") for r in self.raios}
            | {f.get("properties", {}).get("grupo", "") for f in self.feicoes}
        ) - {""}
        if self.rotulos:
            nomes.add("Rótulos de ativos e loggers")
        ordem = [
            "O.S.", "Concentrações", "Poço / Ativo", "Logger",
            "Limites dos bairros", "Eventos de desabastecimento",
            "Raio da O.S.", "O.S. em análise", "Outras concentrações",
            "Rótulos de ativos e loggers",
        ]
        return sorted(nomes, key=lambda x: (ordem.index(x) if x in ordem else 99, x))

    def montar(self, ativas=None):
        if ativas is None:
            ativas = set(self.camadas_disponiveis()) - {
                "Poço / Ativo", "Logger", "Rótulos de ativos e loggers",
            }
        else:
            ativas = set(ativas)
        feicoes = [f for f in self.feicoes if f.get("properties", {}).get("grupo") in ativas]
        raios = [r for r in self.raios if r.get("grupo") in ativas]
        # Os equipamentos prioritários aparecem mesmo com as caixas
        # gerais desmarcadas. A camada geral de cada tipo é independente.
        tipos_equipamento = {"Poço / Ativo", "Logger"}
        circulos_prioritarios = [
            r for r in self.raios
            if r.get("grupo") == "Concentrações"
            or (r.get("grupo") == "Raio da O.S." and "Raio da O.S." in ativas)
        ]
        pontos = [
            p for p in self.pontos
            if p.get("camada") in ativas or (
                p.get("camada") in tipos_equipamento
                and _equipamento_em_raio(p, circulos_prioritarios)
            )
        ]

        def chave_equipamento(p):
            return (p.get("camada"), p["latitude"], p["longitude"],
                    p.get("identificacao"))

        equipamentos_visiveis = {
            chave_equipamento(p) for p in pontos
            if p.get("camada") in tipos_equipamento
        }
        rotulos_visiveis = [
            p for p in self.rotulos
            if chave_equipamento(p) in equipamentos_visiveis
        ]
        pontos_os = [p for p in pontos if p.get("camada") == "O.S."]
        pontos_icone = [
            p for p in pontos
            if p.get("camada") in {"Concentrações", "Outras concentrações",
                                  "Poço / Ativo", "Logger", "O.S. em análise"}
        ]
        outros_pontos = [
            p for p in pontos
            if p.get("camada") not in {"O.S.", "Concentrações",
                "Outras concentrações", "Poço / Ativo", "Logger", "O.S. em análise"}
        ]
        camadas = []
        if feicoes:
            camadas.append(pdk.Layer(
                "GeoJsonLayer",
                {"type": "FeatureCollection", "features": feicoes},
                id="farol_nativo_poligonos", pickable=True,
                stroked=True, filled=True, get_line_color="properties.cor",
                get_fill_color="properties.preenchimento", line_width_min_pixels=1,
            ))
        if raios:
            camadas.append(pdk.Layer(
                "ScatterplotLayer", raios, id="farol_nativo_raios",
                get_position="[longitude, latitude]", get_radius="radius",
                # Antes todos os raios recebiam preenchimento roxo fixo.
                # Respeitar o preenchimento por tipo para distinguir O.S.
                get_fill_color="preenchimento", get_line_color="cor",
                stroked=True, filled=True, line_width_min_pixels=2,
                pickable=False,
            ))
        if pontos_os:
            # O.S. em ScatterplotLayer: milhares de pontos sem criar ícones HTML.
            camadas.append(pdk.Layer(
                "ScatterplotLayer", pontos_os, id="farol_nativo_pontos",
                get_position="[longitude, latitude]", get_fill_color="cor",
                get_line_color=[255, 255, 255, 205], stroked=True,
                line_width_min_pixels=1, get_radius=40,
                radius_min_pixels=4, radius_max_pixels=12,
                pickable=True, auto_highlight=True,
            ))
        if outros_pontos:
            camadas.append(pdk.Layer(
                "ScatterplotLayer", outros_pontos, id="farol_nativo_outros",
                get_position="[longitude, latitude]", get_fill_color="cor",
                get_radius=40, radius_min_pixels=5, radius_max_pixels=13,
                pickable=True, auto_highlight=True,
            ))
        if pontos_icone:
            # Bandeira roxa, gota azul e sinal laranja: símbolos vetoriais.
            camadas.append(pdk.Layer(
                "IconLayer", pontos_icone, id="farol_nativo_icones",
                get_position="[longitude, latitude]", get_icon="icone",
                # Altura visual fixa em pixels: não usar raios geográficos
                # nem escala dependente do zoom para os símbolos SVG.
                # Limites explícitos protegem contra tamanhos inesperados.
                get_size=1, size_scale=28, size_units="pixels",
                size_min_pixels=22, size_max_pixels=30,
                billboard=True,
                pickable=True, auto_highlight=True,
            ))
        if rotulos_visiveis and "Rótulos de ativos e loggers" in ativas:
            rotulos_posicionados = _posicionar_rotulos(rotulos_visiveis)
            if rotulos_posicionados:
                camadas.append(pdk.Layer(
                    "TextLayer", rotulos_posicionados, id="farol_nativo_rotulos",
                    get_position="[longitude, latitude]", get_text="rotulo",
                    # Tamanho geográfico: os rótulos diminuem ao afastar
                    # o zoom, evitando caixas gigantes sobre o mapa regional.
                    # Perto do nível urbano (zoom ~15), mantêm 12 px e o
                    # fundo na cor do marcador com letras brancas.
                    get_size=62, size_units=pdk.types.String("meters"),
                    size_min_pixels=0, size_max_pixels=12,
                    font_weight=700, get_color=[255, 255, 255, 255],
                    background=True, get_background_color="cor_rotulo",
                    background_padding=[2, 1],
                    get_border_color=[255, 255, 255, 220],
                    get_border_width=1,
                    get_pixel_offset="offset_rotulo",
                    get_text_anchor="ancora_rotulo",
                    get_alignment_baseline=pdk.types.String("center"),
                    opacity=1, pickable=False,
                ))
        return pdk.Deck(
            layers=camadas,
            initial_view_state=pdk.ViewState(
                latitude=float(self.location[0]), longitude=float(self.location[1]),
                zoom=float(self.options.get("zoom", 12)), pitch=0,
            ),
            map_style=estilo_mapa_territorial(),
            tooltip={
                "html": (
                    '<div style="max-width:360px;white-space:normal;'
                    'overflow-wrap:anywhere;word-break:break-word;line-height:1.4">'
                    '<b>{titulo}</b><br/>{grupo}<br/>{detalhe}</div>'
                ),
                "style": {
                    "backgroundColor": "#0f172a",
                    "color": "#ffffff",
                    "maxWidth": "360px",
                    "whiteSpace": "normal",
                    "overflowWrap": "anywhere",
                    "wordBreak": "break-word",
                    "lineHeight": "1.4",
                    "padding": "10px 12px",
                    "boxSizing": "border-box",
                },
            },
        )



def focar_concentracao(mapa, concentracoes, codigo, *, zoom=15):
    """Prepara vista centrada no código selecionado, sem mudar os dados do mapa.

    A aplicação apenas configura a vista inicial. O componente Streamlit
    receberá uma nova chave somente no clique do ícone da concentração,
    para aplicar essa vista sem interferir no zoom de outros reruns.
    """
    if not codigo or concentracoes is None or concentracoes.empty:
        return False
    if not {"ID_CONCENTRACAO", "LATITUDE", "LONGITUDE"}.issubset(concentracoes.columns):
        return False
    registro = concentracoes.loc[
        concentracoes["ID_CONCENTRACAO"].astype(str) == str(codigo)
    ]
    if registro.empty:
        return False
    ponto = _coord(
        registro.iloc[0].to_dict(), campo_lat="LATITUDE", campo_lon="LONGITUDE"
    )
    if ponto is None:
        return False
    mapa.location = [ponto[0], ponto[1]]
    mapa.options["zoom"] = float(zoom)
    return True


def _ajustar_vista(mapa):
    # Enquadramento inicial pelos atendimentos e concentrações, não pelo
    # cadastro global de poços/loggers (que pode cobrir vários municípios).
    # Os equipamentos permanecem no mapa, mas não afastam o zoom inicial.
    pts = [p for p in mapa.pontos if p.get("camada") in {
        "O.S.", "Concentrações", "Outras concentrações",
    }]
    if not pts:
        pts = mapa.pontos

    # Um cadastro/O.S. com coordenada plausível mas geograficamente
    # equivocada não pode forçar o enquadramento para escala mundial.
    # O filtro atua somente na vista inicial, sem descartar marcadores.
    if len(pts) >= 3:
        latitudes = sorted(float(p["latitude"]) for p in pts)
        longitudes = sorted(float(p["longitude"]) for p in pts)
        meio = len(pts) // 2
        mediana_lat = latitudes[meio]
        mediana_lon = longitudes[meio]
        proximos = [
            p for p in pts
            if abs(float(p["latitude"]) - mediana_lat) <= 8
            and abs(float(p["longitude"]) - mediana_lon) <= 8
        ]
        if len(proximos) >= 2 and len(proximos) >= len(pts) * 0.6:
            pts = proximos

    if len(pts) == 1:
        mapa.location = [pts[0]["latitude"], pts[0]["longitude"]]
        mapa.options["zoom"] = 15
    elif len(pts) > 1:
        mapa.fit_bounds([
            [p["latitude"], p["longitude"]] for p in pts
        ], max_zoom=15)
    return mapa


def criar_mapa_panorama_v2(concentracoes, raio_m=RAIO_PADRAO,
                            bairros=None, eventos_mapeados=None, pontos_os=None):
    m = MapaDeckFarol()
    m.pontos.extend(_lista_os(pontos_os))
    c, raios = _lista_concentracoes(concentracoes, raio_m)
    m.pontos.extend(c)
    m.raios.extend(raios)
    m.feicoes.extend(_feicoes_bairro(bairros))
    m.feicoes.extend(_feicoes_evento(eventos_mapeados))
    return _ajustar_vista(m)


def criar_mapa(bairros, df_pontos, df_pocos, df_loggers,
               concentracoes, proximidades, mostrar_bairros=True,
               eventos_mapeados=None, raio_circulo=None,
               outras_concentracoes=None, rotulos_equipamentos=False,
               ponto_foco_operacional=None, raio_foco_operacional=None):
    del proximidades
    m = MapaDeckFarol()
    m.pontos.extend(_lista_os(df_pontos))
    identificacoes_pocos = _identificacoes_pocos(df_pocos)
    pocos = _lista_ativos(df_pocos, "Poço / Ativo")
    loggers = _lista_ativos(
        df_loggers, "Logger", identificacoes_pocos=identificacoes_pocos
    )
    m.pontos.extend(pocos + loggers)
    c, raios = _lista_concentracoes(concentracoes, raio_circulo or RAIO_PADRAO)
    m.pontos.extend(c)
    m.raios.extend(raios)
    outras, _ = _lista_concentracoes(outras_concentracoes, RAIO_PADRAO, principal=False)
    m.pontos.extend(outras)
    if mostrar_bairros:
        m.feicoes.extend(_feicoes_bairro(bairros))
    m.feicoes.extend(_feicoes_evento(eventos_mapeados))
    if rotulos_equipamentos:
        m.rotulos.extend(pocos + loggers)

    if ponto_foco_operacional:
        p = _coord(ponto_foco_operacional)
        if p is not None:
            raio = float(raio_foco_operacional or RAIO_PADRAO)
            m.raios.append({
                "latitude": p[0], "longitude": p[1], "radius": raio,
                "cor": COR_RAIO_OS, "preenchimento": FUNDO_RAIO_OS,
                "titulo": "Raio operacional",
                "grupo": "Raio da O.S.",
            })
            m.pontos.append({
                "latitude": p[0], "longitude": p[1],
                "titulo": "O.S. " + str(ponto_foco_operacional.get("Nº da O.S", "")),
                "grupo": "Ponto em análise",
                "detalhe": f"Raio: {raio:.0f} m", "camada": "O.S. em análise",
                "icone": icone_svg("os_em_analise"),
                "cor": COR_RAIO_OS,
            })
            m.location = [p[0], p[1]]
            m.options["zoom"] = 15
            return m
    return _ajustar_vista(m)
