"""Indicadores do menu experimental. Nenhuma importação de páginas executáveis."""
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from lab23_farol import (classificar_status_evento, criar_concentracoes, data_os_historico,
                         limpar_nome_bairro, normalizar_coordenada, normalizar_texto, parse_float)

FUSO = ZoneInfo("America/Fortaleza")


def _no_dia(df, coluna, dia):
    # A base de pressões pode incluir meses de histórico com as mesmas datas.
    datas = {v: data_os_historico(v) for v in df[coluna].unique()}
    return df.loc[df[coluna].map(datas) == dia]


def baixas(medidas, dia):
    grupos = defaultdict(list)
    sem_bairro = 0
    for r in _no_dia(medidas, "Data", dia).to_dict("records"):
        valor = parse_float(str(r["Pressao_MCA"]).lower().removesuffix("mca").strip())
        if valor is None or not 0 <= valor < 10:
            continue
        cidade = normalizar_texto(r["Municipio"])
        bairro = limpar_nome_bairro(r["Bairro"])
        if not cidade or not bairro:
            sem_bairro += 1
            continue
        grupos[cidade, bairro].append(valor)
    linhas = [{"Município": c, "Bairro": b, "Medições": len(v), "Mínima (mca)": min(v)}
              for (c, b), v in sorted(grupos.items())]
    return linhas, sem_bairro


def recuperacao(registros, usuario):
    grupos = defaultdict(list)
    for (dono, cidade), itens in registros.items():
        if dono == usuario:
            for item in itens:
                if item.get("Bairro") and item["Status"] != "Concluído":
                    grupos[cidade, item["Bairro"]].append(item["Status"])
    return [{"Município": c, "Bairro": b, "Apontamentos": len(itens)}
            for (c, b), itens in sorted(grupos.items()) if set(itens) == {"Em recuperação"}]


def em_andamento(eventos):
    return [{"Protocolo": r["Protocolo"], "Cidade": r["Cidade"],
             "Serviço": r["Serviço"], "Início": r["Início"]}
            for r in eventos.to_dict("records")
            if classificar_status_evento(r["Status"])[0] == "Em andamento"]


def contextos(pontos, dia, chave):
    df = _no_dia(pontos, "Dt. Emissão", dia).copy()
    for coluna, eixo in (("Latitude", "lat"), ("Longitude", "lon")):
        df[coluna] = df[coluna].map(lambda v: normalizar_coordenada(v, eixo))
    concentracoes, ordens = criar_concentracoes(df)
    if concentracoes.empty:
        return {}
    grupos = dict(tuple(ordens.groupby("_grupo", sort=False)))
    resultado = {}
    for c in concentracoes.to_dict("records"):
        grupo = grupos[c["GRUPO"]]
        cidades = sorted({str(x).strip() for x in grupo["Cidade"] if str(x).strip()})
        cidade = cidades[0] if cidades else ""
        numeros = [str(x).strip() for x in grupo["Nº da O.S"] if str(x).strip()]
        lat, lon = c["LATITUDE"], c["LONGITUDE"]
        resultado[c["ID_CONCENTRACAO"]] = dict(
            chave=chave(cidade, lat, lon, numeros), municipio=cidade, bairros=c["BAIRROS"],
            latitude=lat, longitude=lon, os=numeros, multiplos_municipios=len(cidades) != 1,
            quantidade=c["QTD_OS"])
    return resultado


def classificar(grupos, vinculos, fichas, sugerir):
    """Vínculos duvidosos ficam separados. A leitura nunca confirma uma associação."""
    por_chave = {v["chave"]: str(v["evento_id"]) for v in vinculos}
    chaves = {c["chave"] for c in grupos.values()}
    pendentes, resolvidas, revisao = [], [], []
    for codigo, c in grupos.items():
        linha = {"Concentração": codigo, "Cidade": c["municipio"],
                 "Bairros": c["bairros"], "O.S.": c["quantidade"]}
        eid = por_chave.get(c["chave"])
        ficha = fichas.get(eid)
        if not ficha:
            if eid or sugerir(vinculos, c["municipio"], c["latitude"], c["longitude"],
                              c["os"], chaves_ativas=chaves):
                revisao.append(linha)
            else:
                pendentes.append(dict(linha, Situação="Sem ficha"))
            continue
        status = normalizar_texto(ficha.get("status"))
        if status.startswith("CONCLUI") or normalizar_texto(ficha.get("finalizado")) == "SIM":
            resolvidas.append(linha)
        elif status == "PENDENTE":
            pendentes.append(dict(linha, Situação="Ficha pendente"))
        elif status != "EM ANDAMENTO":
            revisao.append(linha)
    return pendentes, resolvidas, revisao


def consultar_farol(dia):
    from direcionamento_dados import pedidos_farol
    from integracao_acompanhamento_producao import (chave_concentracao, dados_acompanhamento,
                                                     listar_vinculos, sugerir_recuperacoes)
    pontos, _ = pedidos_farol()
    grupos = contextos(pontos, dia, chave_concentracao)
    if not grupos:
        return [], [], []
    return classificar(grupos, listar_vinculos(), dados_acompanhamento(), sugerir_recuperacoes)


def consultar_eventos():
    from direcionamento_dados import planilha_farol, quadro
    valores = planilha_farol().worksheet("EVENTOS").get_all_values()
    return em_andamento(quadro(valores, ["Status", "Cidade", "Protocolo", "Serviço", "Início"]))


def consultar_pressao(dia):
    from direcionamento_dados import medidas_pressao
    medidas, _ = medidas_pressao()
    return baixas(medidas, dia)


def consultar_pendencias(usuario):
    from pendencias import consultar
    itens = consultar("prisma_pendencias_lista", {
        "select": "titulo,criador,criado_em", "atendido_em": "is.null",
        "direcionado_a": "eq." + usuario, "order": "criado_em.asc,id.asc"})
    return [{"Pendência": i["titulo"], "Criada por": i["criador"],
             "Abertura": datetime.fromisoformat(i["criado_em"].replace("Z", "+00:00")).astimezone(FUSO).strftime("%d/%m %H:%M")}
            for i in itens]
