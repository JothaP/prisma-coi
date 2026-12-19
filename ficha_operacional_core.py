# -*- coding: utf-8 -*-
"""Acompanhamento de Pontos Críticos. Modelo, persistência, PDF e UI independentes.
Importar este módulo não inicia servidor nem requer Google Colab.
"""
from __future__ import annotations
import argparse, copy, json, math, re, tempfile, unicodedata, uuid
from datetime import datetime, date
from zoneinfo import ZoneInfo
from pathlib import Path
from dataclasses import dataclass
from typing import Callable
from reportlab.lib.colors import HexColor, white, Color
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

# 1. Modelo de dados e validação ------------------------------------------------
STATUS_OPTIONS = ['Pendente', 'Em andamento', 'Concluído']
AREA_OPTIONS = ['ETA SUL', 'ETA NORTE', 'Sistema Isolado']
SUPPLY_OPTIONS = ['Gravidade', 'Bombeamento', 'Misto']
MONTHS = 'janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro'.split()

class ValidationError(ValueError):
    """Dados incompatíveis: não substituir o projeto atual."""

def text(v):
    if v is None: return ''
    if not isinstance(v, (str, int, float)): raise ValidationError('Esperado um valor textual ou numérico.')
    return str(v).strip()

def key(v):
    return ''.join(c for c in unicodedata.normalize('NFD', text(v).casefold()) if not unicodedata.combining(c))

def pick(d, *names, default=None):
    for n in names:
        if n in d: return d[n]
    return default

def choice(v, options, label, aliases=None):
    if not text(v): return ''
    lookup = {key(o): o for o in options}
    lookup.update(aliases or {})
    if key(v) not in lookup: raise ValidationError(f'{label}: valor não reconhecido ({text(v)}).')
    return lookup[key(v)]

def hoje_operacional():
    """Data civil de Teresina, inclusive em servidores configurados em UTC."""
    return datetime.now(ZoneInfo("America/Fortaleza")).date()

def formatar_instante(valor):
    if not valor: return ''
    try:
        dt=datetime.fromisoformat(str(valor).replace('Z','+00:00'))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(ZoneInfo("America/Fortaleza")).strftime('%d/%m/%Y %H:%M:%S')
    except (ValueError,TypeError):
        return str(valor)

def date_value(v, label):
    if isinstance(v,date): return v.strftime('%d/%m/%Y')
    s = text(v)
    if not s: return ''
    for fmt in ('%d/%m/%Y', '%Y-%m-%d'):
        try: return datetime.strptime(s, fmt).strftime('%d/%m/%Y')
        except ValueError: pass
    raise ValidationError(f'{label}: use uma data válida no formato DD/MM/AAAA.')

def competence(v):
    s = text(v)
    if not s: return ''
    p = s.split('/')
    if len(p)==2 and key(p[0]) in [key(m) for m in MONTHS]: p[0] = str([key(m) for m in MONTHS].index(key(p[0]))+1)
    try: return datetime.strptime('/'.join(p), '%m/%Y').strftime('%m/%Y')
    except ValueError: raise ValidationError('Competência: use MM/AAAA.')

def number(v, label, integer=False):
    if v is None or v == '': return None
    if isinstance(v, bool): raise ValidationError(f'{label}: informe um número.')
    try:
        n = float(str(v).replace(',', '.'))
        if not math.isfinite(n) or (integer and (n<0 or not n.is_integer())): raise ValueError
        return int(n) if integer else n
    except (ValueError, TypeError, OverflowError): raise ValidationError(f'{label}: valor numérico inválido' + (' (inteiro não negativo).' if integer else '.'))

def activities(v):
    if v is None or v == '': return []
    if isinstance(v, str): v = v.splitlines()
    if not isinstance(v, list): raise ValidationError('Atividades devem ser uma lista ou texto.')
    return [s for a in v if (s:=text(a).lstrip('• ').strip())]

def normalize_asset(a):
    if isinstance(a,str): a={'ativo':a}
    if not isinstance(a,dict): raise ValidationError('Ativo inválido.')
    name=text(pick(a,'ativo','nome','identificacao','identificação','descricao'))
    if not name: raise ValidationError('Informe a identificação de cada ativo ou remova a linha vazia.')
    v=pick(a,'verificado','verificacao','verificação','verificado_em_campo')
    if isinstance(v,bool): v='Sim' if v else 'Não'
    v=choice(v,['Sim','Não'],'Verificação',{'s':'Sim','n':'Não','true':'Sim','false':'Não','1':'Sim','0':'Não','yes':'Sim','no':'Não'})
    dt=date_value(pick(a,'data_verificacao','data','data_verificação'),'Data da verificação')
    # A data histórica é preservada na importação, mesmo se não houver verificação informada.
    return {'ativo':name,'verificado':v,'data_verificacao':dt}

def normalize_identity(data):
    if not isinstance(data,dict): raise ValidationError('Registro inválido.')
    # Nomes legados são preservados sem inferir separadores.
    raw=pick(data,'bairros','bairro','nome_bairro','nome','localidade')
    if not isinstance(raw,list): raw=[raw]
    bairros=[]; seen=set()
    for v in raw:
        nome=' '.join(text(v).split()); k=key(nome)
        if nome and k not in seen:
            bairros.append(nome); seen.add(k)
    if not bairros: raise ValidationError('Selecione pelo menos um bairro.')
    return {'id':text(data.get('id')) or str(uuid.uuid4()),'bairro':', '.join(bairros),'bairros':bairros}

def normalize_summary(data):
    identity=normalize_identity(data)
    r=data.get('resumo',data)
    if not isinstance(r,dict): raise ValidationError('Resumo inválido.')
    resumo={
        'status':choice(pick(r,'status','situacao','situação'),STATUS_OPTIONS,'Status',{'finalizado':'Concluído','finalizada':'Concluído'}),
        'atividades':activities(pick(r,'atividades','atividade','acoes','ações',default=[])),
        'data_atualizacao':date_value(pick(r,'data_atualizacao','atualizacao','data_atualização'),'Atualização do resumo')}
    # Campo opcional e aditivo no JSON v3. O PDF continua lendo a lista textual.
    # Não inventar situação ou data para atividades históricas.
    if 'atividades_detalhes' in r:
        itens=r['atividades_detalhes']
        if not isinstance(itens,list): raise ValidationError('Detalhes de atividades inválidos.')
        normalizados=[]; ids=set()
        for item in itens:
            if not isinstance(item,dict):raise ValidationError('Atividade inválida.')
            desc=text(item.get('descricao')).lstrip('• ').strip()
            ident=text(item.get('id'))
            if not desc or not ident or ident in ids:raise ValidationError('Descrição ou identificador de atividade inválido.')
            ids.add(ident)
            normalizados.append({'id':ident,'descricao':desc,
                'status':choice(item.get('status'),['Não informado',*STATUS_OPTIONS],'Status da atividade') or 'Não informado',
                'data_atualizacao':date_value(item.get('data_atualizacao'),'Atualização da atividade')})
        if [a['descricao'] for a in normalizados]!=resumo['atividades']:
            raise ValidationError('Descrições das atividades e seus detalhes não correspondem.')
        resumo['atividades_detalhes']=normalizados
    return {**identity,'resumo':resumo}

def atividades_edicao(registro):
    """Identidades estáveis para atividades legadas, sem alterar o snapshot salvo."""
    r=registro['resumo']
    if 'atividades_detalhes' in r:return copy.deepcopy(r['atividades_detalhes'])
    return [{'id':str(uuid.uuid5(uuid.NAMESPACE_URL,'prisma-ficha/'+str(registro.get('id','novo'))+'/'+str(i))),
        'descricao':a,'status':'Não informado','data_atualizacao':''}
        for i,a in enumerate(r['atividades'])]

def sugerir_status_atividades(itens):
    if not itens or any(a['status']=='Não informado' for a in itens):return None
    if all(a['status']=='Concluído' for a in itens):return 'Concluído'
    if all(a['status']=='Pendente' for a in itens):return 'Pendente'
    return 'Em andamento'


def normalize_detail(data):
    identity=normalize_identity(data)
    d=data.get('detalhes',data)
    if not isinstance(d,dict): raise ValidationError('Detalhes inválidos.')
    area=pick(d,'area_abrangencia','área_abrangência')
    if area is None: # somente equivalência explícita; zona geográfica não implica ETA
        old=pick(d,'area','área','zona')
        if key(old) in [key(x) for x in AREA_OPTIONS]: area=old
    assets=pick(d,'ativos','ativos_regiao','ativos_na_regiao',default=[])
    if not isinstance(assets,list): raise ValidationError('Ativos devem ser uma lista.')
    loc=pick(d,'localidades','localidades_abrangidas','bairros_localidades','areas_abrangidas')
    if isinstance(loc,list): loc=', '.join(text(x) for x in loc)
    details={'localidades':text(loc), 'area_abrangencia':choice(area,AREA_OPTIONS,'Área de abrangência'),
             'economias_ativas':number(pick(d,'economias_ativas','economias','qtd_economias'),'Economias ativas',True),
             'tipo_abastecimento':choice(pick(d,'tipo_abastecimento','abastecimento','tipo'),SUPPLY_OPTIONS,'Tipo de abastecimento'),
             'reclamacoes_dia':number(pick(d,'reclamacoes_dia','reclamações_dia','reclamacoes_hoje'),'Reclamações do dia',True),
             'reclamacoes_mensais':number(pick(d,'reclamacoes_mensais','reclamações_mensais','reclamacoes_mes'),'Reclamações mensais',True),
             'pressao_media':number(pick(d,'pressao_media','pressão_média'),'Pressão média'),
             'pressao_minima':number(pick(d,'pressao_minima','menor_pressao','pressão_mínima'),'Menor pressão'),
             'pressao_maxima':number(pick(d,'pressao_maxima','maior_pressao','pressão_máxima'),'Maior pressão'),
             'periodo_afericoes':text(pick(d,'periodo_afericoes','periodo','período_aferições')),
             'data_atualizacao':date_value(pick(d,'data_atualizacao','atualizacao','data_atualização'),'Atualização da ficha'),
             'ativos':[normalize_asset(a) for a in assets], 'observacoes':text(pick(d,'observacoes','observações','obs'))}
    ps=[details[k] for k in ('pressao_minima','pressao_media','pressao_maxima') if details[k] is not None]
    if ps!=sorted(ps): raise ValidationError('Pressões incoerentes: menor ≤ média ≤ maior.')
    meta = data.get("integracao", {})
    if not isinstance(meta,dict):
        raise ValidationError("Metadados de integração inválidos.")
    validos = {k:text(meta[k]) for k in ("farol","pressao","farol_aviso","pressao_aviso") if meta.get(k)}
    locks = meta.get("proteger", [])
    if not isinstance(locks,list):
        raise ValidationError("Proteção de indicadores inválida.")
    if locks:
        validos["proteger"] = [f for f in ("farol","pressao") if f in locks]
    return {**identity,'detalhes':details, **({"integracao":validos} if validos else {})}

def normalize_record(data):
    """Compatibilidade com os registros combinados das versões 1 e 2."""
    detail=normalize_detail(data)
    return {**detail,'resumo':normalize_summary(data)['resumo']}

def _normalize_collection(records,normalizer,label):
    if not isinstance(records,list): raise ValidationError(label+': lista inválida ou ausente.')
    out=[]; ids=set(); names=set()
    for i,item in enumerate(records,1):
        try: r=normalizer(item)
        except ValidationError as e: raise ValidationError(f'{label} {i}: {e}') from e
        if r['id'] in ids: raise ValidationError(f'{label}: identificadores duplicados.')
        grupo=tuple(sorted(key(n) for n in r['bairros']))
        if grupo in names: raise ValidationError(f"{label}: grupo de bairros duplicado: {r['bairro']}.")
        ids.add(r['id']); names.add(grupo); out.append(r)
    return out

def normalize_project(payload):
    if isinstance(payload,list): payload={'fichas':payload}
    if not isinstance(payload,dict): raise ValidationError('O rascunho deve conter um objeto JSON ou lista de fichas.')
    version=payload.get('schema_version')
    if version not in (None,1,2,3): raise ValidationError('Versão do rascunho não suportada.')
    records=pick(payload,'fichas','registros','areas','bairros')
    if version==3 or 'resumos' in payload:
        # Na estrutura independente, ausência de resumo não gera registros fictícios.
        resumos=_normalize_collection(payload.get('resumos'),normalize_summary,'Resumo')
        fichas=_normalize_collection(records,normalize_detail,'Ficha')
    else:
        # Migração em memória dos registros legados; IDs e conteúdo preservados.
        antigos=_normalize_collection(records,normalize_record,'Ficha')
        resumos=[normalize_summary(r) for r in antigos]
        fichas=[normalize_detail(r) for r in antigos]
    return {'schema_version':3,'competencia':competence(pick(payload,'competencia','competência')),
            'data_relatorio':date_value(pick(payload,'data_relatorio','data_geral','data'),'Data geral do relatório'),
            **({"sincronizar":True} if payload.get("sincronizar") is True and not payload.get("demonstracao") else {}),
            'demonstracao':payload.get('demonstracao') is True,'resumos':resumos,'fichas':fichas}

def new_project(): return normalize_project({'schema_version':3,'resumos':[],'fichas':[],'competencia':hoje_operacional().strftime('%m/%Y'),'data_relatorio':hoje_operacional().strftime('%d/%m/%Y')})

def _collection(project,collection):
    if collection not in ('resumos','fichas'): raise ValidationError('Coleção inválida.')
    return project[collection]

def find_record(project, rid, collection='fichas'):
    return next((r for r in _collection(project,collection) if r['id']==rid),None)

def upsert_record(project, record, rid=None, collection='fichas'):
    p=normalize_project(project)
    records=_collection(p,collection)
    r=(normalize_summary if collection=='resumos' else normalize_detail)(record)
    if rid is not None:
        old=find_record(p,rid,collection)
        if old is None: raise ValidationError('Registro não encontrado. Reabra o registro.')
        r['id']=rid; records[records.index(old)]=r
    else:
        records.append(r)
    return normalize_project(p),r['id']

def delete_record(project,rid,collection='fichas'):
    p=normalize_project(project)
    if not find_record(p,rid,collection): raise ValidationError('Selecione um registro existente.')
    p[collection]=[r for r in _collection(p,collection) if r['id']!=rid]
    return p

def historico_registro(revisoes,rid,collection):
    """Deriva a trilha de um registro das cópias imutáveis, sem inventar datas."""
    if collection not in ('resumos','fichas'): raise ValidationError('Coleção inválida.')
    section='resumo' if collection=='resumos' else 'detalhes'
    previous=None; out=[]
    for revision in sorted(revisoes,key=lambda x:int(x['revisao'])):
        p=normalize_project(revision['dados'])
        current=find_record(p,rid,collection)
        if current==previous: continue
        if previous is None:
            action='Criação'; changed=['Cadastro']
        elif current is None:
            action='Exclusão'; changed=['Registro removido']
        else:
            action='Alteração'
            changed=['Bairros'] if current['bairros']!=previous['bairros'] else []
            if current.get("integracao")!=previous.get("integracao"): changed.append("Sincronização")
            changed.extend(k for k,v in current[section].items() if previous[section].get(k)!=v)
        record=current if current is not None else previous
        out.append({'revisao':revision['revisao'],'registrado_em':revision.get('registrado_em'),
                    'acao':action,'campos':changed,'data_atualizacao':record[section]['data_atualizacao'],
                    'registro':current})
        previous=current
    return list(reversed(out))

def save_project(project,path):
    p=normalize_project(project); path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
        json.dump(p,f,ensure_ascii=False,indent=2,allow_nan=False); tmp=Path(f.name)
    tmp.replace(path); return str(path)

def load_project(path):
    try: return normalize_project(json.loads(Path(path).read_text(encoding='utf-8-sig')))
    except (OSError,UnicodeError,json.JSONDecodeError) as e: raise ValidationError(f'Não foi possível ler o JSON: {e}') from e

def sorted_records(records):
    def rank(r):
        s=r['resumo']; dt=datetime.strptime(s['data_atualizacao'],'%d/%m/%Y') if s['data_atualizacao'] else datetime.max
        return (STATUS_OPTIONS.index(s['status']) if s['status'] in STATUS_OPTIONS else 3,dt)
    return sorted(records,key=rank)

def display_localities(r):
    raw=r['detalhes']['localidades']; seen={key(n) for n in r.get('bairros',[r['bairro']])}; seen.add(key(r['bairro'])); out=[]
    for x in re.split(r'[,;\n]+',raw):
        s=x.strip()
        if s and key(s) not in seen: out.append(s); seen.add(key(s))
    return ', '.join(out)

# 2. PDF vetorial — os mesmos blocos medidos são desenhados -------------------
BLUE=HexColor('#0027BD'); CYAN=HexColor('#9DEEE7'); TEXT=HexColor('#17223B'); MUTED=HexColor('#5C697D'); LINE=HexColor('#E0E6EE'); SOFT=HexColor('#F6F8FA'); SOFTBLUE=HexColor('#EDF3FE')
STATUS_COLORS=[HexColor('#CE3649'),HexColor('#2367D1'),HexColor('#15845E')]
W,H=landscape(A4); M=33; PW=W-2*M; TOP=H-61; BOTTOM=31; USE=TOP-BOTTOM; GAP=10; SAFETY=3
REG='Helvetica'; BOLD='Helvetica-Bold'; SIZE=9; LEAD=11; INNER=PW-20

def shown(v): return '—' if v is None or v=='' else str(v)
def fmt_num(v):
    if v is None: return '—'
    return (f'{v:,.0f}' if float(v).is_integer() else f'{v:,.10g}').replace(',','_').replace('.',',').replace('_','.')
def pressure(v): return '—' if v is None else fmt_num(v)+' mca'

def wrap(v,width,font=REG,size=SIZE):
    """Quebra inclusive tokens maiores que a coluna. Preserva quebras de parágrafo."""
    s=shown(v); lines=[]
    for para in s.replace('\r\n','\n').replace('\r','\n').split('\n'):
        current=''
        for word in para.split():
            candidate=(current+' '+word).strip()
            if stringWidth(candidate,font,size)<=width: current=candidate; continue
            if current: lines.append(current); current=''
            while stringWidth(word,font,size)>width:
                lo,hi=1,len(word)
                while lo<hi:
                    mid=(lo+hi+1)//2
                    if stringWidth(word[:mid],font,size)<=width: lo=mid
                    else: hi=mid-1
                lines.append(word[:lo]); word=word[lo:]
            current=word
        lines.append(current)
    return lines or ['']

def t(c,x,y,s,size=SIZE,font=REG,color=TEXT,align='left'):
    c.setFont(font,size); c.setFillColor(color)
    {'left':c.drawString,'center':c.drawCentredString,'right':c.drawRightString}[align](x,y,str(s))

def lines_draw(c,x,top,lines,size=SIZE,lead=LEAD,font=REG,color=TEXT,align='left'):
    for i,line in enumerate(lines): t(c,x,top-size-i*lead,line,size,font,color,align)

def box(c,x,y,w,h,fill=white,stroke=LINE,r=5):
    c.setFillColor(fill); c.setStrokeColor(stroke); c.setLineWidth(.55); c.roundRect(x,y,w,h,r,stroke=1,fill=1)

def gradient(c,x,y,w,h,cover=False):
    c.saveState(); p=c.beginPath(); p.rect(x,y,w,h); c.clipPath(p,stroke=0,fill=0)
    c.linearGradient(x,y,x+w,y,[BLUE,CYAN],extend=True)
    c.setStrokeColor(white); c.setStrokeAlpha(.13 if cover else .18); c.setLineWidth(22 if cover else 10)
    cx=x+w-6; cy=y+h/2
    for r in ((135,185,235,285) if cover else (44,80,116)):
        c.circle(cx,cy,r,stroke=1,fill=0)
    c.restoreState()

def header(c,title,subtitle,page,demo):
    gradient(c,0,H-47,W,47); t(c,M,H-19,title,12,BOLD,white); t(c,M,H-33,subtitle,7.5,REG,white)
    c.setStrokeColor(LINE); c.line(M,19,W-M,19)
    t(c,M,8,'Acompanhamento de Pontos Críticos | Abastecimento de Água'+(' | DADOS DE DEMONSTRAÇÃO' if demo else ''),6.5,REG,MUTED)
    t(c,W-M,8,f'Página {page}',6.5,REG,MUTED,'right')

def draw_cover(c,p,page=1,emissao=None):
    gradient(c,0,0,W,H,True)
    t(c,58,H-94,'CONTROLE OPERACIONAL',10,BOLD,white)
    t(c,58,H-145,'ACOMPANHAMENTO DE',27,BOLD,white)
    t(c,58,H-178,'PONTOS CRÍTICOS',27,BOLD,white)
    c.setStrokeColor(CYAN); c.setLineWidth(4); c.line(58,H-198,190,H-198)
    t(c,58,H-238,'Abastecimento de Água',15,REG,white)
    t(c,58,H-278,'Panorama consolidado das áreas em acompanhamento',10,REG,white)
    if p['demonstracao']: t(c,58,H-305,'DADOS DE DEMONSTRAÇÃO — NÃO OPERACIONAIS',10,BOLD,white)
    # Uma única faixa neutra, contínua, substitui as duas caixas isoladas.
    # Preserva o PNG institucional original, com sua transparência e proporção.
    c.setFillColor(HexColor('#F7FAFC')); c.rect(0,0,W,110,stroke=0,fill=1)
    c.setFillColor(CYAN); c.rect(0,110,W,2,stroke=0,fill=1)
    logo_path=Path(__file__).resolve().parent/'assets'/'logos'/'logo_aguas_de_teresina.png'
    if logo_path.is_file():
        logo=ImageReader(str(logo_path))
        iw,ih=logo.getSize()
        scale=min(148/iw,43/ih)
        lw,lh=iw*scale,ih*scale
        c.drawImage(logo,58,55-lh/2,width=lw,height=lh,mask='auto')
    value=(emissao or hoje_operacional()).strftime('%d/%m/%Y')
    t(c,W-58,76,'COMPETÊNCIA',8,BOLD,MUTED,'right')
    t(c,W-58,49,value,19,BOLD,BLUE,'right')
    t(c,W-M,12,f'Página {page}',7,REG,MUTED,'right')

def marker(c,x,y,status,show_text=False,radius=6):
    """Marcadores vetoriais reutilizados em status geral, atividades e legenda."""
    if status not in STATUS_OPTIONS:
        c.saveState(); c.setStrokeColor(MUTED); c.setLineWidth(.8)
        c.circle(x,y,radius-.5,stroke=1,fill=0); c.restoreState()
        if show_text:t(c,x+radius+4,y-2.5,'Não informado',8)
        return
    idx=STATUS_OPTIONS.index(status)
    # Escala o símbolo inteiro; evita traços desproporcionais em atividades.
    c.saveState(); c.translate(x,y); c.scale(radius/6,radius/6)
    c.setFillColor(STATUS_COLORS[idx]); c.circle(0,0,6,stroke=0,fill=1)
    c.setStrokeColor(white); c.setLineWidth(1.35); c.setLineCap(1)
    if idx==0:
        c.line(-2.5,-2.5,2.5,2.5); c.line(-2.5,2.5,2.5,-2.5)
    elif idx==1:
        c.arc(-3.3,-3.3,3.3,3.3,30,245); c.line(0,0,0,2.1); c.line(0,0,2,0)
    else:
        p=c.beginPath(); p.moveTo(-3,0); p.lineTo(-1,-2); p.lineTo(3,2.5); c.drawPath(p)
    c.restoreState()
    if show_text:t(c,x+radius+4,y-2.5,status,8)

def linhas_atividades_pdf(registro,largura):
    """Cada atividade tem um marcador só, inclusive em quebras de linha/página."""
    linhas=[]; marcadores={}
    for item in atividades_edicao(registro):
        marcadores[len(linhas)]=item['status']
        linhas.extend(wrap(item['descricao'],largura-25))
    return linhas or ['—'],marcadores

def table_header(c,x,top,widths,labels):
    c.setFillColor(BLUE); c.rect(x,top-16,sum(widths),16,fill=1,stroke=0)
    for w,label in zip(widths,labels): t(c,x+7,top-11,label,7,BOLD,white); x+=w
    return top-16

def table_row(c,x,top,widths,columns,height,shade=False,center=(),status=None,activity_markers=None,verification=False):
    c.setFillColor(SOFT if shade else white); c.setStrokeColor(LINE); c.setLineWidth(.35); c.rect(x,top-height,sum(widths),height,fill=1,stroke=1)
    for j,(w,ls) in enumerate(zip(widths,columns)):
        if j: c.line(x,top-height,x,top)
        if status is not None and j==1: marker(c,x+w/2,top-height/2,status)
        elif j==2 and activity_markers is not None:
            lines_draw(c,x+18,top-3,ls)
            for i,s in activity_markers.items():marker(c,x+10,top-8-i*LEAD,s,radius=3.4)
        elif verification and j==1 and ls and ls[0] in ('Sim','Não'):
            # Sim/Não permanece escrito; cor e símbolo são complementares.
            v=ls[0]; xx=x+w/2
            marker(c,xx-13,top-8,'Concluído' if v=='Sim' else 'Pendente',radius=3.4)
            t(c,xx-6,top-11,v,8,REG,TEXT)
        elif j in center: lines_draw(c,x+w/2,top-3,ls,align='center')
        else: lines_draw(c,x+7,top-3,ls,font=BOLD if status is not None and j==0 else REG)
        x+=w
    return top-height

def draw_summary(c,p,page):
    records=sorted_records(p['resumos']); widths=[PW*.25,PW*.10,PW*.50,PW*.15]; first=True; y=0
    def start():
        nonlocal y
        header(c,'RESUMO GERAL'+('' if first else ' | Continuação'),'Panorama das áreas em acompanhamento',page,p['demonstracao']); y=TOP
        if first:
            t(c,M,y-7,f"Data geral do relatório: {shown(p['data_relatorio'])}  |  Registros de acompanhamento: {len(records)}",8,REG,MUTED); y-=17
            vals=[len(records)]+[sum(r['resumo']['status']==s for r in records) for s in STATUS_OPTIONS]
            cw=(PW-21)/4
            for i,(label,val,col) in enumerate(zip(['TOTAL','PENDENTES','EM ANDAMENTO','CONCLUÍDOS'],vals,[BLUE]+STATUS_COLORS)):
                x=M+i*(cw+7); c.setFillColor(SOFT); c.roundRect(x,y-34,cw,34,4,stroke=0,fill=1); c.setFillColor(col); c.rect(x,y-2,cw,2,stroke=0,fill=1); t(c,x+9,y-14,label,7,BOLD,MUTED); t(c,x+cw-10,y-27,val,18,BOLD,col,'right')
            y-=47
        y=table_header(c,M,y,widths,['BAIRROS','STATUS','ATIVIDADES','ATUALIZAÇÃO'])
    def finish():
        nonlocal page,first
        t(c,M,BOTTOM+5,'Legenda:',7,REG,MUTED)
        for i,s in enumerate([*STATUS_OPTIONS,'Não informado']): marker(c,M+57+125*i,BOTTOM+8,s,True)
        c.showPage(); page+=1; first=False
    start()
    if not records: t(c,M+7,y-15,'Nenhum acompanhamento registrado.',9,REG,MUTED)
    for i,r in enumerate(records):
        s=r['resumo']; a,marcas=linhas_atividades_pdf(r,widths[2])
        n=wrap(r['bairro'],widths[0]-14,BOLD); d=wrap(s['data_atualizacao'],widths[3]-14)
        columns=[n,[],a,d]; total=max(map(len,columns)); pos=0
        # Acompanhamentos curtos ficam inteiros se couberem em uma página nova.
        h_integral=max(19,total*LEAD+7)
        capacidade_nova=TOP-16-(BOTTOM+24)
        if h_integral<=capacidade_nova and h_integral>y-(BOTTOM+24):
            finish(); start()
        while pos<total:
            available=y-(BOTTOM+24); maxlines=int((available-7)//LEAD)
            if maxlines<1: finish(); start(); continue
            take=min(total-pos,maxlines); h=max(19,take*LEAD+7)
            if h>available: finish(); start(); continue
            chunk=[ls[pos:pos+take] for ls in columns]
            if pos and not chunk[0]: chunk[0]=wrap(r['bairro']+' (continuação)',widths[0]-14,BOLD)[:take]
            marcadores={k-pos:v for k,v in marcas.items() if pos<=k<pos+take}
            y=table_row(c,M,y,widths,chunk,h,i%2==1,center=(3,),status=s['status'],activity_markers=marcadores); pos+=take
            if pos<total: finish(); start()
    finish(); return page

@dataclass
class Block:
    height: float
    draw: Callable
    kind: str=''

# Every block's drawing uses the exact lines used to calculate its height.
def label_block(label,values):
    ls=wrap(values,INNER-14); blocks=[]
    for offset in range(0,len(ls),35):
        part=ls[offset:offset+35]; h=17+len(part)*LEAD
        def draw(c,x,y,part=part,h=h,offset=offset):
            box(c,x,y-h+3,INNER,h-3,SOFTBLUE if label.startswith('LOCALIDADES') else SOFT)
            t(c,x+7,y-9,label+(' | Continuação' if offset else ''),7,BOLD,BLUE); lines_draw(c,x+7,y-12,part)
        blocks.append(Block(h,draw))
    return blocks

def bands(fields,operational=False):
    gap=6; cw=(INNER-3*gap)/4; labels=[wrap(k,cw-12,BOLD,7) for k,v in fields]
    sizes=[11 if operational and j<3 else 9 for j in range(4)]
    fonts=[BOLD if operational and j<3 else REG for j in range(4)]
    leads=[13 if operational else LEAD]*4
    vals=[wrap(v,cw-12,fonts[j],sizes[j]) for j,(k,v) in enumerate(fields)]; lh=max(map(len,labels))*8
    # For unusually long period strings, split across multiple bands instead of reducing fonts.
    blocks=[]; total=max(map(len,vals))
    for off in range(0,total,30):
        sub=[v[off:off+30] for v in vals]; h=lh+max(len(ls)*leads[j] for j,ls in enumerate(sub))+13
        def draw(c,x,y,sub=sub,h=h):
            for j,(lab,ls) in enumerate(zip(labels,sub)):
                xx=x+j*(cw+gap); box(c,xx,y-h+3,cw,h-3,SOFTBLUE if operational else SOFT,LINE,4); lines_draw(c,xx+6,y-5,lab,7,8,BOLD,BLUE if operational else MUTED); lines_draw(c,xx+6,y-7-lh,ls,sizes[j],leads[j],fonts[j],BLUE if operational and j<3 else TEXT)
        blocks.append(Block(h,draw))
    return blocks

ASSET_WIDTHS=[INNER*.66,INNER*.17,INNER*.17]
ASSET_HEAD=26

def asset_blocks(assets):
    out=[]
    for i,a in enumerate(assets):
        cols=[wrap(a['ativo'],ASSET_WIDTHS[0]-14),wrap(a['verificado'],ASSET_WIDTHS[1]-14),wrap(a['data_verificacao'],ASSET_WIDTHS[2]-14)]
        n=max(map(len,cols))
        for off in range(0,n,35):
            chunk=[ls[off:off+35] for ls in cols]; h=max(15,max(map(len,chunk))*LEAD+4)
            def draw(c,x,y,chunk=chunk,h=h,i=i,off=off): table_row(c,x,y,ASSET_WIDTHS,chunk,h,i%2==1,center=(1,2),verification=off==0)
            out.append(Block(h,draw,'asset'))
    return out

def title_blocks(r):
    d=r['detalhes']; ls=wrap(r['bairro'],INNER-207,BOLD,12); out=[]
    for off in range(0,len(ls),25):
        sub=ls[off:off+25]; h=max(30,len(sub)*14+4)
        def draw(c,x,y,sub=sub,off=off):
            lines_draw(c,x,y-2,sub,12,14,BOLD,BLUE)
            if off==0:
                for j,(label,val) in enumerate([('RECLAMAÇÕES DO DIA',d['reclamacoes_dia']),('RECLAMAÇÕES MENSAIS',d['reclamacoes_mensais'])]):
                    xx=x+INNER-196+j*100; box(c,xx,y-25,96,25,SOFTBLUE,LINE,4); t(c,xx+48,y-9,label,7,BOLD,MUTED,'center'); t(c,xx+48,y-21,fmt_num(val),12,BOLD,BLUE,'center')
        out.append(Block(h,draw))
    return out

def detail_blocks(r):
    d=r['detalhes']; out=title_blocks(r)
    out+=bands([('ÁREA DE ABRANGÊNCIA',d['area_abrangencia']),('ECONOMIAS ATIVAS (APROXIMADO)',fmt_num(d['economias_ativas'])),('TIPO DE ABASTECIMENTO',d['tipo_abastecimento']),('ATUALIZAÇÃO',d['data_atualizacao'])])
    out+=bands([('PRESSÃO MÉDIA',pressure(d['pressao_media'])),('MENOR PRESSÃO',pressure(d['pressao_minima'])),('MAIOR PRESSÃO',pressure(d['pressao_maxima'])),('PERÍODO DAS AFERIÇÕES',d['periodo_afericoes'])],operational=True)
    loc=display_localities(r)
    if loc: out+=label_block('LOCALIDADES ABRANGIDAS',loc)
    out+=asset_blocks(d['ativos']) if d['ativos'] else label_block('ATIVOS NA REGIÃO','—')
    out+=label_block('OBSERVAÇÕES OPERACIONAIS',d['observacoes'])
    return out

def calculate_panel_height(blocks,continuation=False):
    return 16+(22 if continuation else 0)+sum(b.height+(ASSET_HEAD if b.kind=='asset' and (i==0 or blocks[i-1].kind!='asset') else 0) for i,b in enumerate(blocks))

def paginate_panels(records):
    pages=[]; pending=[]
    for r in records:
        blocks=detail_blocks(r); h=calculate_panel_height(blocks)
        if h<=USE-SAFETY:
            if pending and (len(pending)==2 or sum(x[3] for x in pending)+GAP+h+SAFETY>USE): pages.append(pending); pending=[]
            pending.append((r,blocks,False,h)); continue
        if pending: pages.append(pending); pending=[]
        group=[]; continuation=False
        for b in blocks:
            if group and calculate_panel_height(group+[b],continuation)>USE-SAFETY:
                pages.append([(r,group,continuation,calculate_panel_height(group,continuation))]); group=[]; continuation=True
            if calculate_panel_height([b],continuation)>USE-SAFETY: raise RuntimeError('Bloco excede área útil; paginação interrompida.')
            group.append(b)
        if group: pages.append([(r,group,continuation,calculate_panel_height(group,continuation))])
    if pending: pages.append(pending)
    return pages

def draw_detail_panel(c,r,blocks,continuation,h,top):
    x=M+10; box(c,M,top-h,PW,h,white,LINE,8); y=top-8
    if continuation:
        # Repetição curta do contexto; o nome integral já consta no bloco original.
        name=wrap(r['bairro'],INNER-110,BOLD,11)[0]
        t(c,x,y-10,name+' | Continuação',11,BOLD,BLUE); y-=22
    for i,b in enumerate(blocks):
        if b.kind=='asset' and (i==0 or blocks[i-1].kind!='asset'):
            t(c,x,y-7,'ATIVOS NA REGIÃO',7,BOLD,BLUE); y-=10; y=table_header(c,x,y,ASSET_WIDTHS,['ATIVO / IDENTIFICAÇÃO','VERIFICAÇÃO','DATA'])
        b.draw(c,x,y); y-=b.height
    assert y>=top-h+7-0.01

def generate_pdf(project_payload,output_path,emissao=None):
    p=normalize_project(project_payload); path=Path(output_path); path.parent.mkdir(parents=True,exist_ok=True)
    c=canvas.Canvas(str(path),pagesize=(W,H),pageCompression=1); c.setTitle('Acompanhamento de Pontos Críticos | Abastecimento de Água'); c.setAuthor('Controle Operacional')
    draw_cover(c,p,emissao=emissao or hoje_operacional()); c.showPage(); page=draw_summary(c,p,2) if p['resumos'] or not p['fichas'] else 2
    if not p['fichas'] and not p['resumos']:
        header(c,'ACOMPANHAMENTO DE PONTOS CRÍTICOS | FICHAS DETALHADAS','Abastecimento de Água',page,p['demonstracao'])
        t(c,M,TOP-15,'Nenhuma ficha detalhada registrada.',9,REG,MUTED); c.showPage(); page+=1
    for panels in paginate_panels(p['fichas']):
        header(c,'ACOMPANHAMENTO DE PONTOS CRÍTICOS | FICHAS DETALHADAS','Abastecimento de Água',page,p['demonstracao']); top=TOP
        for r,blocks,cont,h in panels: draw_detail_panel(c,r,blocks,cont,h,top); top-=h+GAP
        c.showPage(); page+=1
    c.save(); return str(path)
