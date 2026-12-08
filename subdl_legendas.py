"""Busca e armazenamento local de legendas SubDL para o catálogo."""
import hashlib, html, io, json, re, sqlite3, threading, time, urllib.parse, urllib.request, uuid, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
STORE=ROOT/'legendas'
DB=ROOT/'legendas.sqlite3'
CANDIDATES={}; LOCK=threading.Lock()
KEY=''

def configurar(key):
 global KEY
 KEY=key.strip()

def db():
 c=sqlite3.connect(DB,timeout=20)
 c.execute('CREATE TABLE IF NOT EXISTS legendas(id TEXT PRIMARY KEY,pagina TEXT NOT NULL,temporada INTEGER NOT NULL,episodio INTEGER NOT NULL,nome TEXT NOT NULL,conteudo TEXT NOT NULL,criada REAL NOT NULL)')
 return c

def contexto(data):
 pagina=str(data.get('pagina',''))[:2048]
 if not pagina.startswith(('https://','http://')):raise ValueError('Título inválido')
 temporada=int(data.get('temporada') or 0);episodio=int(data.get('episodio') or 0)
 if not episodio:
  text=' '.join(str(data.get(k) or '') for k in ('arquivo','versao','episodio_texto'))
  m=re.search(r'(?i)(?:S|T)(\d{1,2})[ ._-]*E(\d{1,3})',text)
  if m:temporada,episodio=int(m.group(1)),int(m.group(2))
 if not 0<=temporada<=999 or not 0<=episodio<=9999:raise ValueError('Episódio inválido')
 return pagina,temporada,episodio

def busca(data):
 if not KEY:raise ValueError('Configure a chave da API SubDL no servidor.')
 pagina,season,episode=contexto(data);nome=str(data.get('nome','')).strip()[:200]
 if not nome:raise ValueError('Título não informado.')
 nome=re.sub(r'(?i)\s*[-–:]?\s*\d+\s*[ªaº°]?\s*temporada.*','',nome)
 nome=re.sub(r'\s*\((?:19|20)\d\d\).*','',nome).strip()
 q={'film_name':nome,'languages':'BR_PT','unpack':'1','subs_per_page':'30'}
 if season and episode:q.update(type='tv',season=str(season),episode=str(episode))
 url='https://api.subdl.com/api/v2/subtitles/search?'+urllib.parse.urlencode(q)
 req=urllib.request.Request(url,headers={'Authorization':'Bearer '+KEY,'User-Agent':'MinhaFlix/1.0','Accept':'application/json'})
 with urllib.request.urlopen(req,timeout=25) as r:result=json.load(r)
 if not result.get('status'):raise ValueError('SubDL: '+str(result.get('error') or 'Não foi possível buscar legendas.'))
 options=[];now=time.time()
 with LOCK:
  for k,v in list(CANDIDATES.items()):
   if now-v['time']>3600:del CANDIDATES[k]
  for sub in result.get('subtitles',[]):
   files=sub.get('unpack_files') or []
   if files:
    choices=[x for x in files if str(x.get('format','')).lower() in ('srt','vtt') and (not episode or not x.get('episode') or int(x['episode'])==episode) and (not season or not x.get('season') or int(x['season'])==season)]
   else:choices=[sub]
   for f in choices:
    path=urllib.parse.urlsplit(str(f.get('url',''))).path
    if not path.startswith('/subtitle/'):continue
    token=uuid.uuid4().hex;label=str(f.get('release_name') or f.get('name') or sub.get('release_name') or 'Legenda')[:250]
    CANDIDATES[token]={'path':path,'context':(pagina,season,episode),'nome':label,'time':now}
    options.append({'id':token,'nome':label,'autor':str(sub.get('author') or '')[:80]})
 return options

def baixar(data):
 token=str(data.get('id',''));context=contexto(data)
 with LOCK: candidate=CANDIDATES.get(token)
 if not candidate or candidate['context']!=context or time.time()-candidate['time']>3600:raise ValueError('Busca expirada. Pesquise a legenda novamente.')
 req=urllib.request.Request('https://dl.subdl.com'+candidate['path'],headers={'User-Agent':'MinhaFlix/1.0','X-API-Key':KEY})
 with urllib.request.urlopen(req,timeout=30) as response:raw=response.read(5*1024*1024+1)
 if len(raw)>5*1024*1024:raise ValueError('Arquivo de legenda excede o limite.')
 if raw.startswith(b'PK'):
  with zipfile.ZipFile(io.BytesIO(raw)) as z:
   files=[f for f in z.infolist() if not f.is_dir() and Path(f.filename).suffix.lower() in ('.srt','.vtt') and f.file_size<=2*1024*1024]
   if len(files)!=1:raise ValueError('Este pacote contém várias legendas; selecione um episódio específico.')
   raw=z.read(files[0])
 if len(raw)>2*1024*1024:raise ValueError('Legenda muito grande.')
 for enc in ('utf-8-sig','cp1252'):
  try:content=raw.decode(enc);break
  except UnicodeDecodeError:continue
 else:raise ValueError('Codificação de legenda não suportada.')
 if not re.search(r'\d{1,2}:\d{2}:\d{2}[,.]\d{3}\s*-->',content):raise ValueError('Formato de legenda não suportado; escolha SRT ou VTT.')
 lid=hashlib.sha256((repr(context)+candidate['path']).encode()).hexdigest()
 with db() as c:c.execute('INSERT OR REPLACE INTO legendas VALUES (?,?,?,?,?,?,?)',(lid,*context,candidate['nome'],content,time.time()))
 return {'id':lid,'nome':candidate['nome']}

def listar(data):
 page,season,ep=contexto(data)
 with db() as c: rows=c.execute('SELECT id,nome FROM legendas WHERE pagina=? AND temporada=? AND episodio=? ORDER BY criada DESC',(page,season,ep)).fetchall()
 return [{'id':a,'nome':b} for a,b in rows]

def render(lid,fmt='srt',shift=0,*,conteudo=None):
 if not re.fullmatch('[0-9a-f]{64}',lid):raise ValueError('Legenda inválida.')
 shift=max(-600,min(600,float(shift)))
 if conteudo is None:
  with db() as c:row=c.execute('SELECT conteudo FROM legendas WHERE id=?',(lid,)).fetchone()
  if not row:raise ValueError('Legenda não encontrada.')
  conteudo=row[0]
 content=conteudo.replace('\r\n','\n').replace('\r','\n').lstrip('\ufeff')
 def change(m):
  h,mi,s,ms=map(int,m.groups());n=max(0,((h*60+mi)*60+s)*1000+ms+round(shift*1000));h,n=divmod(n,3600000);mi,n=divmod(n,60000);s,ms=divmod(n,1000)
  return f'{h:02}:{mi:02}:{s:02}{"." if fmt=="vtt" else ","}{ms:03}'
 content=re.sub(r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})',change,content)
 if fmt=='vtt':
  if not content.startswith('WEBVTT'):content='WEBVTT\n\n'+content
 elif content.startswith('WEBVTT'):content=re.sub(r'^WEBVTT[^\n]*\n+', '',content,count=1)
 return content
