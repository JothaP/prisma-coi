from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datetime import date
import pytest
from ficha_operacional_territorio import resolver,validar_equivalencia
from ficha_operacional_integracoes import preparar_pressao,resumir_pressao,preparar_farol,resumir_farol,consultar_ativos,indexar_ativos,mesclar_ativos,_poligonos
from ficha_operacional_economias import consultar_grupos

def test_equivalencias():
    e=validar_equivalencia("pressao","Bairro X","Vila Antiga",["Bairro X","Itararé"])
    assert resolver(["Bairro X"],["vila antiga"],"pressao",[e])=={"Bairro X":["vila antiga"]}
    assert resolver(["Bairro X"],["vila antiga"],"farol",[e])=={"Bairro X":[]}
    assert resolver(["Santa Maria da Codipi"],["STA MARIA DA CODIPI"],"farol")=={"Santa Maria da Codipi":["STA MARIA DA CODIPI"]}
    with pytest.raises(ValueError):validar_equivalencia("matriculas","Itararé II","Itararé",["Itararé II","Itararé"])
    with pytest.raises(ValueError):validar_equivalencia("matriculas","Itararé II","Itararé",["Itararé II"])
    assert consultar_grupos({("vila antiga",):3},["Bairro X"],equivalencias=[{**e,"fonte":"matriculas"}])["total"]==3

def test_pressao():
    h=["ID","Data","Municipio","Bairro","Pressao_MCA"]
    hoje=date(2026,12,4)
    rows=[h,["a","28/11/2026","TERESINA","AROEIRA","0"],
        ["b","04/12/2026","Teresina","Primavera","10,5"],
        ["c","27/11/2026","TERESINA","AROEIRA","100"],["d","04/12/2026","Teresina","AROEIRA",""],
        ["e","04/12/2026","Timon","Primavera","90"]]
    grupos,invalidas=preparar_pressao(rows,[[h,rows[1],["f","01/12/2026","TERESINA","AROEIRA","4,5"]]],hoje)
    r=resumir_pressao(grupos,["Aroeiras","Primavera"])
    assert r["n"]==3 and r["valores"]["_med"]==5.0 and r["valores"]["_min"]==0.0 and r["valores"]["_max"]==10.5
    assert r["valores"]["_per"]=="28/11/2026 a 04/12/2026" and invalidas==1
    assert resumir_pressao(grupos,["Itararé"])["valores"] is None

def test_farol():
    h=["Nº da O.S","Cidade","Bairro","Dt. Emissão"]
    hoje=date(2026,12,4)
    rows=[h,["1","Teresina","AROEIRA","04/12/2026"],["1","Teresina","Primavera","04/12/2026"],
        ["2","Teresina","Primavera","03/12/2026"],["3","Timon","Primavera","04/12/2026"]]
    meta=[["BASE","ATUALIZADO_EM"],["PONTOS","04/12/2026 08:00:00"]]
    base=preparar_farol(rows,meta,hoje)
    assert resumir_farol(base,["Aroeiras","Primavera"])["total"]==1
    assert resumir_farol(base,["Aroeiras","Primavera"])["aplicavel"]
    assert not resumir_farol(base,["Itararé"])["aplicavel"]
    assert not resumir_farol(preparar_farol(rows,[],hoje),["Primavera"])["aplicavel"]

def test_ativos():
    from shapely.geometry import box
    linhas=[{"MUNICIPIO":"TERESINA","IDENTIFICACAO_ATIVO":"PL-THE-PCO0004","NOME_POCO":"THE-148","LATITUDE":"-5","LONGITUDE":"-42"}]
    idx=indexar_ativos([("a",box(-43,-6,-41,-4)),("b",box(-40,-6,-39,-4))],linhas)
    assert len(idx["a"])==1 and not idx["b"]
    antigos=[{"ativo":"PL-THE-PCO0004","verificado":"Sim","data_verificacao":"01/12/2026"}]
    assert mesclar_ativos(antigos,idx["a"])==antigos

def test_base_geografica_real():
    root=Path(__file__).resolve().parents[1]
    import csv
    geo=_poligonos(root/"geodados/municipios/NM_MUN_Teresina.gpkg")
    with (root/"dados/pocos.csv").open(encoding="utf-8-sig") as f:
        idx=indexar_ativos(geo,csv.DictReader(f))
    assert len(idx)>10 and sum(map(len,idx.values()))>0


def test_prefixos_numericos_catalogo_m5():
    from ficha_operacional_territorio import chave_equivalencia
    assert chave_equivalencia("48. ITARARE")==chave_equivalencia("Itararé")=="itarare"
    assert chave_equivalencia("12) AROEIRAS")==chave_equivalencia("AROEIRA")
    assert chave_equivalencia("7 de Setembro")=="7 de setembro"
    assert chave_equivalencia("48. ITARARÉ II")=="itarare ii"
    assert chave_equivalencia("ITARARÉ 2")=="itarare 2"
    assert resolver(["48. ITARARE II"],["ITARARE"],"geografia")=={"48. ITARARE II":[]}
    for fonte in ("matriculas","pressao","farol","geografia"):
        assert resolver(["48. ITARARE"],["itarare"],fonte)=={"48. ITARARE":["itarare"]}
    assert consultar_grupos({("itarare",):12,("itarare ii",):3},["48. ITARARE"])["total"]==12
    hoje=date(2026,12,4)
    grupos,inv=preparar_pressao([["ID","Data","Municipio","Bairro","Pressao_MCA"],
        ["a","04/12/2026","TERESINA","ITARARE","5"]],[],hoje)
    assert resumir_pressao(grupos,["48. ITARARE"])["valores"]["_med"]==5
    base=preparar_farol([["Nº da O.S","Cidade","Bairro","Dt. Emissão"],
        ["1","Teresina","ITARARE","04/12/2026"]],[["BASE","ATUALIZADO_EM"],
        ["PONTOS","04/12/2026 08:00:00"]],hoje)
    assert resumir_farol(base,["48. ITARARE"])["aplicavel"]
    assert resumir_farol(base,["48. ITARARE"])["total"]==1

def test_itarare_base_real():
    from ficha_operacional_economias import ler_base
    root=Path(__file__).resolve().parents[1]
    grupos=ler_base(root/"dados/matriculas.xlsx")
    economias=consultar_grupos(grupos,["48. ITARARE"])
    assert not economias["ausentes"] and economias["total"]>0
    ativos=consultar_ativos(["48. ITARARE"],[])
    assert not ativos["sem"], "O polígono de Itararé precisa corresponder ao catálogo"
    print("ITARARE_VALIDACAO: matriculas_distintas="+str(economias["total"])+
          "; ativos_no_poligono="+str(len(ativos["ativos"])))


def test_farol_registros_incompletos_nao_bloqueiam_contagem_positiva():
    h=["Nº da O.S","Cidade","Bairro","Dt. Emissão","Status OS","Latitude","Longitude"]
    hoje=date(2026,12,4)
    meta=[["BASE","ATUALIZADO_EM"],["PONTOS","04/12/2026 08:00:00"]]
    rows=[h,["1","Teresina","ITARARE","04/12/2026","PEND","",""],
        ["1","Teresina","ITARARE","04/12/2026","EXEC","",""],
        ["2","Teresina","ITARARE","2026-12-04T09:15:20.123","CANC","",""],
        ["3","Teresina","ITARARE","04/12/2026 09:15:20.123","EXOC","",""],
        ["","Teresina","Primavera","04/12/2026","PEND","",""],
        ["4","Teresina","","04/12/2026","PEND","",""],
        ["NaN","Teresina","ITARARE","04/12/2026","PEND","",""],
        ["5","Teresina","ITARARE","sem data","PEND","",""],
        ["6","Teresina","ITARARE","03/12/2026","PEND","",""],
        ["7","Timon","ITARARE","04/12/2026","PEND","",""],
        ["8","Teresina","ITARARE II","04/12/2026","PEND","",""]]
    base=preparar_farol(rows,meta,hoje)
    r=resumir_farol(base,["48. ITARARE"])
    assert r["total"]==3 and r["aplicavel"]
    assert r["sem_id"]==2 and r["sem_id_local"]==1
    assert r["sem_bairro"]==1 and r["sem_data"]==1 and r["cobertura_incerta"]
    assert not resumir_farol(base,["48. ITARARE","Bairro desconhecido"])["aplicavel"]
    assert not resumir_farol(preparar_farol(rows,[],hoje),["48. ITARARE"])["aplicavel"]
    assert not resumir_farol(base,["Primavera"])["aplicavel"]

def test_farol_zero_e_inconsistencia_em_outro_bairro():
    h=["Nº da O.S","Cidade","Bairro","Dt. Emissão"]
    hoje=date(2026,12,4)
    meta=[["BASE","ATUALIZADO_EM"],["PONTOS","04/12/2026 08:00:00"]]
    rows=[h,["1","Teresina","ITARARE","03/12/2026"],
        ["","Teresina","Primavera","04/12/2026"],
        ["2","Teresina","Primavera","data inválida"]]
    r=resumir_farol(preparar_farol(rows,meta,hoje),["48. ITARARE"])
    assert r["total"]==0 and r["aplicavel"] and not r["cobertura_incerta"]
    rows.append(["3","Teresina","Não informado","04/12/2026"])
    r=resumir_farol(preparar_farol(rows,meta,hoje),["48. ITARARE"])
    assert r["total"]==0 and not r["aplicavel"] and r["cobertura_incerta"]
