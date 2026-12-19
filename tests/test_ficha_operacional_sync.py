from datetime import date
from copy import deepcopy
from ficha_operacional_core import new_project, upsert_record, normalize_project
from ficha_operacional_sync import aplicar
from ficha_operacional_integracoes import preparar_farol

DIA=date(2026,12,19)
HORA="19/12/2026 08:00:00"

def projeto():
    p,_=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"data_atualizacao":"10/12/2026","observacoes":"manter","reclamacoes_dia":9,"reclamacoes_mensais":23}})
    return p

def test_opt_in_protecao_e_revisao():
    p=projeto()
    base={"a":[(DIA,2),(DIA,6)]}
    assert aplicar(p,"pressao",base,[],HORA)[0]==p
    p["sincronizar"]=True
    assert "sincronizar" not in normalize_project({**p,"demonstracao":True})
    original=deepcopy(p)
    resultado,n=aplicar(p,"pressao",base,[],HORA)
    f=resultado["fichas"][0]
    assert n["atualizadas"]==1 and f["integracao"]["pressao"]==HORA
    assert f["detalhes"]["pressao_media"]==4 and f["detalhes"]["data_atualizacao"]=="10/12/2026"
    assert p==original and f["detalhes"]["observacoes"]=="manter"
    f["integracao"]["proteger"]=["pressao"]
    assert aplicar(resultado,"pressao",{},[],HORA)[0]==resultado

def test_zero_incerteza_e_parcial():
    p={**projeto(),"sincronizar":True}
    linhas=[["OS","Cidade","Bairro","Dt Emissao"],["1","Teresina","A","18/12/2026"]]
    def atualizar():
        base=preparar_farol(linhas,[["Base","Atualizado em"],["PONTOS",HORA]],DIA)
        return aplicar(p,"farol",base,[],HORA)[0]["fichas"][0]
    assert atualizar()["detalhes"]["reclamacoes_dia"]==0
    linhas.append(["","Teresina","A","19/12/2026"])
    assert atualizar()["detalhes"]["reclamacoes_dia"]==9
    linhas.extend([["2","Teresina","A","19/12/2026"]]*2)
    f=atualizar()
    assert f["detalhes"]["reclamacoes_dia"]==1 and f["detalhes"]["reclamacoes_mensais"]==23
    assert f["integracao"]["farol_aviso"]=="Cobertura parcial"
    p["fichas"][0]["bairros"].append("B")
    assert aplicar(p,"pressao",{"a":[(DIA,2)]},[],HORA)[1]["pendentes"]==1
