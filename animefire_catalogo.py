"""Armazenamento incremental do catálogo AnimeFire."""
import hashlib,json,sqlite3,time,urllib.parse,urllib.request,urllib.error
from pathlib import Path
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DB=ROOT/'animefire_catalogo.sqlite3'
HEADERS={'User-Agent':'Mozilla/5.0','Referer':'https://animefire.one/','Origin':'https://animefire.one'}
def db():
 c=sqlite3.connect(DB,timeout=30);c.execute('PRAGMA journal_mode=WAL')
 c.execute('CREATE TABLE IF NOT EXISTS titulos(id TEXT PRIMARY KEY, dados TEXT NOT NULL, estado TEXT NOT NULL DEFAULT "pendente", erro TEXT NOT NULL DEFAULT "")')
 c.execute('CREATE TABLE IF NOT EXISTS episodios(id TEXT PRIMARY KEY, anime_id TEXT NOT NULL, dados TEXT NOT NULL, dub_id TEXT NOT NULL, leg_id TEXT NOT NULL, dub_hash TEXT NOT NULL, leg_hash TEXT NOT NULL)')
 c.execute('CREATE INDEX IF NOT EXISTS ep_anime ON episodios(anime_id)')
 for col in ('dub_id','leg_id','dub_hash','leg_hash'):c.execute('CREATE INDEX IF NOT EXISTS ep_'+col+' ON episodios('+col+')')
 c.execute('CREATE TABLE IF NOT EXISTS paginas(numero INTEGER PRIMARY KEY)');return c

def get(path):
 req=urllib.request.Request('https://api.animefire.one'+path,headers=HEADERS)
 for n in range(5):
  try:
   with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
  except (urllib.error.URLError,TimeoutError,OSError) as e:
   if isinstance(e,urllib.error.HTTPError) and e.code not in (429,500,502,503,504):raise
   if n==4:raise
   delay=60 if isinstance(e,urllib.error.HTTPError) and e.code==429 else min(30,2**n)
   print('Origem indisponível; nova tentativa em',delay,'segundos.',flush=True);time.sleep(delay)

def slug_id(pagina):
 u=urllib.parse.urlparse(pagina); m=__import__('re').fullmatch(r'/anime/([A-Za-z0-9_-]+)',u.path)
 return m.group(1) if u.scheme=='https' and u.netloc=='animefire.one' and m else None

def name(hero):
 titles=hero.get('titles') or {}
 return titles.get('BR') or next((s for s in titles.values() if s),'Anime sem título')

def key(eid,audio):
 text='animefire:'+eid+':'+audio
 return hashlib.sha256(text.encode()).hexdigest(),hashlib.sha1(text.encode()).hexdigest()

def save_title(data):
 hero=data['hero'];aid=hero['id'];eps=data.get('episodes') or []
 title={'id':aid,'nome':name(hero),'imagem':hero.get('poster_src') or '', 'sinopse':hero.get('synopsis') or '', 'nota':hero.get('score'), 'generos':hero.get('genres') or [],'data':hero.get('published_at') or '', 'tipo':data.get('format') or '', 'total':len(eps)}
 with closing(db()) as c:
  c.execute('BEGIN IMMEDIATE')
  c.execute('INSERT OR REPLACE INTO titulos(id,dados,estado,erro) VALUES(?,?,?,?)',(aid,json.dumps(title,ensure_ascii=False),'ok',''))
  for ep in eps:
   if not ep.get('id'):continue
   di,dh=key(ep['id'],'dublado');li,lh=key(ep['id'],'legendado')
   c.execute('INSERT OR REPLACE INTO episodios VALUES(?,?,?,?,?,?,?)',(ep['id'],aid,json.dumps(ep,ensure_ascii=False),di,li,dh,lh))
  c.commit()
 return title

def summary_to_pending(x):
 aid=x.get('id')
 if not aid:return
 with closing(db()) as c:
  c.execute('INSERT OR IGNORE INTO titulos(id,dados,estado) VALUES(?,?,?)',(aid,json.dumps(x,ensure_ascii=False),'pendente'));c.commit()

def title(aid):
 with closing(db()) as c:r=c.execute("SELECT dados FROM titulos WHERE id=? AND estado='ok'",(aid,)).fetchone()
 return json.loads(r[0]) if r else None

def titles():
 if not DB.exists():return []
 with closing(db()) as c: rows=c.execute("SELECT dados FROM titulos WHERE estado='ok'").fetchall()
 return [json.loads(r[0]) for r in rows]

def episodes(aid):
 with closing(db()) as c:rows=c.execute('SELECT dados FROM episodios WHERE anime_id=?',(aid,)).fetchall()
 return sorted((json.loads(x[0]) for x in rows),key=lambda e:(e.get('season') or 0,e.get('number') or 0))

def find(column,value):
 if column not in ('dub_id','leg_id','dub_hash','leg_hash'):raise ValueError('Campo inválido')
 if not DB.exists():return None
 with closing(db()) as c:r=c.execute('SELECT anime_id,dados FROM episodios WHERE '+column+'=?',(value,)).fetchone()
 return (title(r[0]),json.loads(r[1])) if r else None

def atualizar(aid):return save_title(get('/anime/'+urllib.parse.quote(aid,safe='')+'?v=3')['data'])
