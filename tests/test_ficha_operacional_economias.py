from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ficha_operacional_economias import agregar_matriculas,totalizar,ler_base

def test_uniao_e_normalizacao():
    grupos=agregar_matriculas([("001","São José"),("001"," SAO  JOSE "),("001","Centro"),
        (2.0,"Centro"),("2","Centro"),("003","São José"),(None,"Centro"),("005","")])
    assert totalizar(grupos,["São José"])==(2,())
    assert totalizar(grupos,["Centro"])==(2,())
    assert totalizar(grupos,["Centro","São José"])==(3,())
    assert totalizar(grupos,["Centro","Outro"])==(None,("Outro",))
    assert totalizar(grupos,[])==(None,())

def test_planilha_multiplas_abas(tmp_path):
    from openpyxl import Workbook
    w=Workbook(); a=w.active
    a.append(["BAIRRO","NUM_LIGACAO","END_LIGACAO"])
    a.append(["A","001","não utilizado"]); a.append(["A","002","não utilizado"])
    b=w.create_sheet(); b.append(["NUM_LIGACAO","BAIRRO"])
    b.append(["001","B"]); b.append(["003","B"])
    c=w.create_sheet(); c.append(["sem cadastro"])
    path=tmp_path/"matriculas.xlsx"; w.save(path)
    assert totalizar(ler_base(path),["A","B"])==(3,())

def test_base_real():
    path=Path(__file__).resolve().parents[1]/"dados"/"matriculas.xlsx"
    grupos=ler_base(path)
    bairros={b for grupo in grupos for b in grupo}
    assert len(bairros)>1
    assert sum(grupos.values())>0
    total,_=totalizar(grupos,sorted(bairros))
    assert total==sum(grupos.values())
