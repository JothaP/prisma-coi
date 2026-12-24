"""Identidade por ocorrência. O código do agrupamento só vale para a tela atual."""
from copy import deepcopy
from uuid import uuid4

STATUS = ("Pendente", "Em Andamento", "Concluído")


def identidade(cidade, numero):
    numero = str(numero).strip().upper()
    return f"{str(cidade).strip().upper()} · {numero}" if numero and numero not in {"NAN", "NONE", "<NA>"} else ""


def situacao(fichas, grupo):
    ordens = set(grupo["os"])
    ids = [i for i, f in fichas.items() if not f.get("incorporada")
           and ordens.intersection(f["os"])]
    ids.sort(key=lambda i: fichas[i]["numero"])
    ocupadas = {o for i in ids for o in fichas[i]["os"]}
    revistas = {o for i in ids for o in fichas[i].get("revistas", [])}
    return ids, sorted(ordens - ocupadas - revistas)


def registrar(ficha, texto, autor, quando, **dados):
    ficha["historico"].append(dict(acao=texto, autor=autor, quando=quando, **dados))


def incorporar(ficha, novas, autor, quando):
    novas = sorted(set(novas) - set(ficha["os"]))
    if novas:
        ficha["os"] = sorted(set(ficha["os"]).union(novas))
        registrar(ficha, f"Incorporadas {len(novas)} O.S.", autor, quando, ordens=novas)


def atualizar(fichas, grupos, quando):
    """Só cresce com correspondência integral, exclusiva e ainda aberta."""
    resultado = deepcopy(fichas)
    for grupo in grupos.values():
        ids, novas = situacao(fichas, grupo)
        if len(ids) != 1 or not novas or not grupo["seguro"]:
            continue
        f = fichas[ids[0]]
        if set(f.get("pendentes",[])).intersection(novas):
            continue
        if f["status"] != STATUS[-1] and set(f["os"]).issubset(grupo["os"]):
            incorporar(resultado[ids[0]], novas, "Farol · automático", quando)
    return resultado


def salvar(fichas, grupo, identificador, campos, novas, autor, quando, nota=""):
    resultado = deepcopy(fichas)
    novas = sorted(set(novas))
    if not campos["titulo"].strip() or campos["status"] not in STATUS:
        raise ValueError("Informe o título e o status da ocorrência.")
    if novas:
        ids, livres = situacao(fichas, grupo)
        if not set(novas).issubset(livres) or (identificador and identificador not in ids):
            raise ValueError("Confira novamente as O.S. disponíveis.")
    if not identificador:
        if not novas:
            raise ValueError("Selecione pelo menos uma O.S. para iniciar.")
        identificador = uuid4().hex
        f = resultado[identificador] = dict(
            numero=1+max((x["numero"] for x in fichas.values()), default=0),
            origem=novas, os=novas, historico=[], criado_em=quando, criado_por=autor,
            municipio=grupo["municipio"], bairros=grupo["bairros"],
            latitude=grupo["latitude"], longitude=grupo["longitude"],
            eventos=grupo.get("eventos", []), revistas=[])
        acao = "Ocorrência criada"
    else:
        f = resultado[identificador]
        if f.get("incorporada"):
            raise ValueError("Esta ocorrência já foi consolidada.")
        if novas and campos["status"] == STATUS[-1] and f["status"] == STATUS[-1]:
            raise ValueError("Reabra a ocorrência para incorporar as novas O.S.")
        incorporar(f, novas, autor, quando)
        acao = "Reaberta" if f["status"] == STATUS[-1] and campos["status"] != STATUS[-1] else "Ficha atualizada"
    if grupo:
        f["pendentes"] = sorted(set(situacao(fichas,grupo)[1]) - set(novas))
    if campos["status"] == STATUS[-1]:
        if f.get("status") != STATUS[-1]:
            f["data_finalizacao"] = quando
            acao += " · concluída"
    else:
        f["data_finalizacao"] = ""
    f.update(campos)
    registrar(f, acao, autor, quando, nota=nota, campos=dict(campos))
    return resultado


def revisar(fichas, grupo, principal, autor, quando, consolidar=False):
    resultado = deepcopy(fichas)
    ids, livres = situacao(fichas, grupo)
    if principal not in ids:
        raise ValueError("Selecione uma ocorrência do grupo.")
    f = resultado[principal]
    if consolidar:
        if len(ids) < 2 or f["status"] == STATUS[-1]:
            raise ValueError("Escolha uma ficha aberta como principal.")
        f["pendentes"] = livres
        for i in ids:
            if i == principal:
                continue
            outra = resultado[i]
            outra["incorporada"] = principal
            incorporar(f, outra["os"], autor, quando)
            f["revistas"] = sorted(set(f["revistas"]).union(outra["revistas"]))
            registrar(outra, f"Consolidada na ficha {f['numero']:03}", autor, quando)
            registrar(f, f"Consolidada com a ficha {outra['numero']:03}", autor, quando, origem=i)
    elif livres:
        f["revistas"] = sorted(set(f["revistas"]).union(livres))
        registrar(f, "Mantidas sem vínculo por decisão do analista", autor, quando, ordens=livres)
    return resultado
