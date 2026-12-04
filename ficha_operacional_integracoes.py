"""Leituras de indicadores da Ficha operacional, sem importar páginas Streamlit."""
from collections import defaultdict,Counter
from datetime import date,datetime,timedelta
from pathlib import Path
from statistics import mean
import csv,math,re,sqlite3,json
import streamlit as st
from ficha_operacional_territorio import resolver,normalizar_bairro,chave_equivalencia

RAIZ=Path(__file__).resolve().parent
PLANILHA_M1="15iN3YEGyxk3l1ZKaHJJp-BvTfVHqpd7gL1GX3RbAKUU"

def _campo(v): return re.sub(r"[^a-z0-9]","",normalizar_bairro(v))
def _texto(v): return str(v if v is not None else "").strip()
def _num(v):
    try:
        x=float(_texto(v).replace(",","."))
        return x if math.isfinite(x) else None
    except (ValueError,TypeError): return None

def _dia(v):
    if isinstance(v,datetime): return v.date()
    if isinstance(v,date): return v
    s=_texto(v).strip("'")
    for f in ("%d/%m/%Y","%d/%m/%y","%Y-%m-%d","%d-%m-%Y","%Y/%m/%d",
              "%d/%m/%Y %H:%M:%S","%d/%m/%Y %H:%M","%Y-%m-%d %H:%M:%S","%Y-%m-%d %H:%M"):
        try: return datetime.strptime(s,f).date()
        except ValueError: pass
    try:
        if re.fullmatch(r"\d{5}(?:[.,]\d+)?",s):
            n=float(s.replace(",","."))
            if 20000<=n<=90000:return date(1899,12,30)+timedelta(days=int(n))
        if re.match(r"^\d{4}-\d{2}-\d{2}T",s): return datetime.fromisoformat(s.replace("Z","+00:00")).date()
    except (ValueError,OverflowError): pass
    return None

def registros(valores,campos):
    if not valores: raise ValueError("Cabeçalho da fonte indisponível.")
    idx=defaultdict(list)
    for i,h in enumerate(valores[0]): idx[_campo(h)].append(i)
    if not set(campos)<=set(idx): raise ValueError("Cabeçalho da fonte incompatível.")
    for linha in valores[1:]:
        if not any(_texto(v) for v in linha): continue
        d={}
        for k,indices in idx.items():
            if not k:continue
            valores_c={_texto(linha[i]) for i in indices if i<len(linha) and _texto(linha[i])}
            if len(valores_c)>1 and k in campos: raise ValueError("Colunas essenciais conflitantes.")
            d[k]=sorted(valores_c)[0] if valores_c else ""
        yield d

def preparar_pressao(valores,arquivos,hoje):
    inicio=hoje-timedelta(days=6)
    vistos=set()
    grupos=defaultdict(list)
    invalidas=0
    campos=("id","data","municipio","bairro","pressaomca")
    # Dados atuais prevalecem; somente os arquivos dos meses da janela entram.
    for fonte in [valores,*arquivos]:
        for r in registros(fonte,campos):
            dia=_dia(r["data"])
            if not dia or not inicio<=dia<=hoje or _campo(r["municipio"])!="teresina":continue
            bairro=normalizar_bairro(r["bairro"])
            if not bairro:continue
            ident=("id",r["id"]) if r["id"] else ("conteudo",tuple(r.get(k,"") for k in (
                "data","municipio","bairro","latitude","longitude","pressaomca","observacao","matricula","codprotocolo")))
            if ident in vistos:continue
            vistos.add(ident)
            p=_num(r["pressaomca"])
            if p is None or p<0:
                invalidas+=1;continue
            grupos[bairro].append((dia,p))
    # Cache contém somente estatísticas/valores sem matrícula ou identificador.
    return dict(grupos),invalidas

def resumir_pressao(grupos,bairros,equivalencias=()):
    mapa=resolver(bairros,grupos,"pressao",equivalencias)
    nomes={n for ns in mapa.values() for n in ns}
    amostra=[v for n in nomes for v in grupos[n]]
    sem=[b for b,ns in mapa.items() if not ns]
    if not amostra:return {"n":0,"sem":sem,"valores":None}
    ds=[x[0] for x in amostra]; ps=[x[1] for x in amostra]
    periodo=min(ds).strftime("%d/%m/%Y")
    if min(ds)!=max(ds):periodo+=" a "+max(ds).strftime("%d/%m/%Y")
    return {"n":len(ps),"sem":sem,"valores":{"_min":round(min(ps),2),"_med":round(mean(ps),2),
        "_max":round(max(ps),2),"_per":periodo}}

def _dia_farol(valor):
    """Compatível com data_os_historico do M3, mantendo suporte a serial Sheets."""
    dia=_dia(valor)
    if dia is not None:return dia
    texto=_texto(valor)
    if not texto or texto.lower() in {"nan","none","nat","-","null"}:return None
    # Não interpretar números isolados ou textos relativos como datas.
    if not re.search(r"\d",texto) or re.fullmatch(r"[\d.,+-]+",texto):return None
    import pandas as pd
    try:
        dt=pd.to_datetime(texto,dayfirst=True,errors="coerce")
        return dt.date() if pd.notna(dt) else None
    except (ValueError,TypeError,OverflowError):return None

def _vazio_farol(valor):
    return normalizar_bairro(valor) in {"","nan","none","null","nat","-","--","n/a","nao informado","sem informacao"}

def preparar_farol(valores,metadados,hoje):
    header={_campo(h) for h in valores[0]} if valores else set()
    os_col=next((k for k in ("nodaos","ndaos","numerodaos","nos","numeroos","os") if k in header),None)
    if not os_col:raise ValueError("Coluna de O.S. ausente.")
    conhecidos=set(); vinculos=defaultdict(set)
    sem_id_bairros=Counter(); sem_data_bairros=Counter(); sem_bairro=0
    for r in registros(valores,(os_col,"cidade","bairro","dtemissao")):
        if _campo(r["cidade"])!="teresina":continue
        bairro="" if _vazio_farol(r["bairro"]) else normalizar_bairro(r["bairro"])
        if bairro:conhecidos.add(bairro)
        dia=_dia_farol(r["dtemissao"])
        if dia is None:
            sem_data_bairros[bairro]+=1
            continue
        if dia!=hoje:continue
        if not bairro:
            sem_bairro+=1;continue
        os_id="" if _vazio_farol(r[os_col]) else normalizar_bairro(r[os_col]).upper()
        if re.fullmatch(r"\d+\.0+",os_id):os_id=os_id.split(".")[0]
        if not os_id:
            sem_id_bairros[bairro]+=1;continue
        vinculos[os_id].add(bairro)
    atualizado=""
    if metadados and [_campo(x) for x in metadados[0]][:2]==["base","atualizadoem"]:
        for linha in metadados[1:]:
            if len(linha)>=2 and _campo(linha[0])=="pontos":atualizado=_texto(linha[1])
    return {"grupos":dict(Counter(tuple(sorted(v)) for v in vinculos.values())),
        "conhecidos":sorted(conhecidos),"atualizado":atualizado,"fresco":_dia_farol(atualizado)==hoje,
        "sem_id":sum(sem_id_bairros.values()),"sem_bairro":sem_bairro,
        "sem_id_bairros":dict(sem_id_bairros),"sem_data_bairros":dict(sem_data_bairros)}

def resumir_farol(base,bairros,equivalencias=()):
    mapa=resolver(bairros,base["conhecidos"],"farol",equivalencias)
    nomes={n for ns in mapa.values() for n in ns}
    total=sum(q for ns,q in base["grupos"].items() if nomes.intersection(ns))
    sem=[b for b,ns in mapa.items() if not ns]
    sem_id_local=sum(n for bairro,n in base.get("sem_id_bairros",{}).items() if bairro in nomes)
    sem_data_local=sum(n for bairro,n in base.get("sem_data_bairros",{}).items() if not bairro or bairro in nomes)
    sem_data=sum(base.get("sem_data_bairros",{}).values())
    cobertura_incerta=bool(base["sem_bairro"] or sem_id_local or sem_data_local)
    # Contagens positivas identificadas não são bloqueadas por registros
    # incompletos. O aviso permanece visível inclusive após o preenchimento.
    # Zero exige correspondência de todos os bairros, importação no dia
    # e nenhuma linha incompleta potencialmente pertencente à seleção.
    # Uma seleção territorial parcialmente resolvida nunca vira total completo.
    aplicavel=bool(bairros) and base["fresco"] and not sem and (total>0 or not cobertura_incerta)
    return {**{k:base[k] for k in ("fresco","atualizado","sem_id","sem_bairro")},
        "total":total,"sem":sem,"aplicavel":aplicavel,
        "sem_data":sem_data,"sem_id_local":sem_id_local,"sem_data_local":sem_data_local,
        "cobertura_incerta":cobertura_incerta}

def _permissao(modulo):
    from auth import tem_acesso_modulo
    if not tem_acesso_modulo(modulo):raise PermissionError("Sem permissão de consulta ao Módulo "+modulo+".")

@st.cache_resource(show_spinner=False)
def _cliente():
    import gspread
    from google.oauth2.service_account import Credentials
    raw=st.secrets["gcp_json"]
    creds=Credentials.from_service_account_info(json.loads(raw) if isinstance(raw,str) else dict(raw),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    return gspread.authorize(creds)

@st.cache_data(ttl=180,max_entries=2,show_spinner=False)
def _ler_pressao(hoje):
    from historico_pressao_supabase import ativo,_configuracao,_listar_ano,_ler_mes,PASTAS
    valores=_cliente().open_by_key(PLANILHA_M1).worksheet("baixa_pressao").get_all_values()
    arquivos=[]
    if ativo():
        url,chave=_configuracao()
        inicio=hoje-timedelta(days=6)
        meses={inicio.strftime("%Y-%m"),hoje.strftime("%Y-%m")}
        for ano in {inicio.year,hoje.year}:
            for caminho in _listar_ano(url,chave,PASTAS["1"],ano):
                if Path(caminho).stem in meses:
                    h,ls=_ler_mes(url,chave,caminho);arquivos.append([h,*ls])
    return preparar_pressao(valores,arquivos,hoje)

def consultar_pressao(bairros,equivalencias,hoje):
    _permissao("1")
    grupos,invalidas=_ler_pressao(hoje)
    return {**resumir_pressao(grupos,bairros,equivalencias),"invalidas":invalidas}

@st.cache_data(ttl=60,max_entries=2,show_spinner=False)
def _ler_farol(hoje):
    sid=str(st.secrets.get("farol_producao_spreadsheet_id","")).strip()
    if not sid or sid=="1plvaCyZ23zAIjasrFnJxZm9Q-jB85AbCtSjIizhuoKg":
        raise ValueError("Fonte de produção do Farol não configurada.")
    sh=_cliente().open_by_key(sid)
    valores=sh.worksheet("PONTOS").get_all_values()
    # Metadados ausentes não equivalem a base atualizada.
    try: meta=sh.worksheet("FAROL_ATUALIZACOES").get_all_values()
    except Exception: meta=[]
    return preparar_farol(valores,meta,hoje)

def consultar_farol(bairros,equivalencias,hoje):
    _permissao("3")
    return resumir_farol(_ler_farol(hoje),bairros,equivalencias)

def _poligonos(caminho):
    """GPKG somente leitura, subárea explícita tem precedência sobre bairro-pai."""
    from shapely import wkb
    from shapely.ops import transform
    from shapely.validation import make_valid
    from pyproj import CRS,Transformer
    quote=lambda v:'"'+v.replace('"','""')+'"'
    def nome(v):
        s=_texto(v)
        return "" if s.lower() in {"","nan","none","null","novo elemento","new feature"} else s
    out=[]
    with sqlite3.connect(Path(caminho).resolve().as_uri()+"?mode=ro",uri=True) as db:
        for tabela,gcol,srs in db.execute("select table_name,column_name,srs_id from gpkg_geometry_columns"):
            cols={_campo(r[1]):r[1] for r in db.execute("pragma table_info("+quote(tabela)+")")}
            bairro=next((cols[k] for k in ("nmbairro","nomebairro","bairro","nome") if k in cols),None)
            sub=next((cols[k] for k in ("nmsubarea","nomesubarea","subarea","nomesubregiao","subregiao","name","nomelocalidade","localidade") if k in cols and cols[k]!=bairro),None)
            if not bairro and not sub:continue
            sr=db.execute("select organization,organization_coordsys_id,definition from gpkg_spatial_ref_sys where srs_id=?",(srs,)).fetchone()
            if not sr:raise ValueError("SRC do polígono desconhecido.")
            try: crs=CRS.from_user_input(f"{sr[0]}:{sr[1]}")
            except Exception: crs=CRS.from_wkt(sr[2])
            conv=None if crs.equals(CRS.from_epsg(4326)) else Transformer.from_crs(crs,4326,always_xy=True)
            sel=[gcol]+[k for k in (bairro,sub) if k]
            for row in db.execute("select "+",".join(map(quote,sel))+" from "+quote(tabela)):
                r=dict(zip(sel,row)); bruto=r[gcol]
                n=nome(r.get(sub)) or nome(r.get(bairro))
                if not bruto or not n:continue
                bruto=bytes(bruto); tamanho={0:0,1:32,2:48,3:48,4:64}.get((bruto[3]>>1)&7)
                if bruto[:2]!=b"GP" or tamanho is None:continue
                g=wkb.loads(bruto[8+tamanho:])
                if conv:g=transform(conv.transform,g)
                if not g.is_valid:g=make_valid(g)
                if g.is_empty:continue
                if g.geom_type in ("Polygon","MultiPolygon"):
                    out.append((normalizar_bairro(n),g))
                elif g.geom_type=="GeometryCollection":
                    out.extend((normalizar_bairro(n),part) for part in g.geoms if part.geom_type in ("Polygon","MultiPolygon") and not part.is_empty)
    if not out:raise ValueError("Nenhum polígono de bairro disponível.")
    return out

def indexar_ativos(poligonos,linhas):
    from shapely.geometry import Point
    from shapely.prepared import prep
    geos=[(n,prep(g)) for n,g in poligonos]
    indice=defaultdict(dict)
    for r in linhas:
        if _campo(r.get("MUNICIPIO"))!="teresina":continue
        cod=_texto(r.get("IDENTIFICACAO_ATIVO")); nome=_texto(r.get("NOME_POCO"))
        lat,lon=_num(r.get("LATITUDE")),_num(r.get("LONGITUDE"))
        if not cod or lat is None or lon is None or not (-90<=lat<=90 and -180<=lon<=180) or lat==0 or lon==0:continue
        rotulo=cod+(" — "+nome if nome else "")
        ponto=Point(lon,lat)
        for n,g in geos:
            if g.covers(ponto):indice[n][cod.upper()]=rotulo
    return {n:list(indice[n].values()) for n,_ in poligonos}

@st.cache_data(max_entries=1,show_spinner=False)
def _indice_ativos(geo,csv_path,assinaturas):
    poligonos=_poligonos(geo)
    with open(csv_path,encoding="utf-8-sig",newline="") as f:
        return indexar_ativos(poligonos,csv.DictReader(f))

def consultar_ativos(bairros,equivalencias):
    geo=RAIZ/"geodados"/"municipios"/"NM_MUN_Teresina.gpkg"
    csv_path=RAIZ/"dados"/"pocos.csv"
    assinaturas=tuple((p.stat().st_size,p.stat().st_mtime_ns) for p in (geo,csv_path))
    idx=_indice_ativos(str(geo),str(csv_path),assinaturas)
    mapa=resolver(bairros,idx,"geografia",equivalencias)
    ativos={}
    for ns in mapa.values():
        for n in ns:
            for a in idx[n]: ativos[a.split(" — ",1)[0].upper()]=a
    return {"ativos":sorted(ativos.values()),"sem":[b for b,ns in mapa.items() if not ns]}

def mesclar_ativos(anteriores,selecionados):
    """Não apaga verificações, datas ou entradas manuais."""
    out=[dict(a) for a in anteriores]
    nomes={normalizar_bairro(a.get("ativo")) for a in out}
    codigos={m.upper() for a in out for m in re.findall(r"\bPL-[A-Z0-9]+-[A-Z]+\d+\b",_texto(a.get("ativo")),re.I)}
    for a in selecionados:
        cod,_,nome=a.partition(" — ")
        if cod.upper() in codigos or normalizar_bairro(a) in nomes or (nome and normalizar_bairro(nome) in nomes):continue
        out.append({"ativo":a,"verificado":"Não","data_verificacao":""})
        codigos.add(cod.upper());nomes.add(normalizar_bairro(a))
    return out
