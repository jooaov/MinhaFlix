"""Notas IMDb locais; correspondências confirmadas pelo identificador TMDB."""
import shutil,sqlite3,threading,time
from pathlib import Path
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DB=ROOT/'imdb_notas.sqlite3'
LOCK=threading.Lock(); CACHE={}; LAST=0.0

def db():
 c=sqlite3.connect(DB,timeout=30);c.execute('PRAGMA journal_mode=WAL')
 c.execute('CREATE TABLE IF NOT EXISTS notas (imdb_id TEXT PRIMARY KEY, nota REAL NOT NULL, votos INTEGER NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS vinculos (pagina TEXT PRIMARY KEY, imdb_id TEXT, estado TEXT NOT NULL, titulo TEXT NOT NULL, atualizado REAL NOT NULL)')
 return c

def mapa():
 global CACHE,LAST
 if not DB.exists():return {}
 with LOCK:
  if time.monotonic()-LAST<10:return CACHE
  with closing(db()) as c:
   rows=c.execute('SELECT v.pagina,v.imdb_id,n.nota,n.votos FROM vinculos v LEFT JOIN notas n ON n.imdb_id=v.imdb_id').fetchall()
  CACHE={p:{'imdb_id':i,'nota_imdb':n,'imdb_votos':v} for p,i,n,v in rows};LAST=time.monotonic()
  return CACHE

def compactar_se_necessario():
 if not DB.is_file():return 0
 with closing(sqlite3.connect(DB,timeout=5,isolation_level=None)) as c:
  paginas=c.execute('PRAGMA page_count').fetchone()[0]
  livres=c.execute('PRAGMA freelist_count').fetchone()[0]
  tamanho=c.execute('PRAGMA page_size').fetchone()[0]
  if livres*tamanho<32*1024**2 or livres<0.25*paginas:return 0
  if shutil.disk_usage(DB.parent).free<3*paginas*tamanho:return 0
  c.execute('VACUUM')
  depois=c.execute('PRAGMA page_count').fetchone()[0]
  return max(0,(paginas-depois)*tamanho)

def aplicar(items):
 ratings=mapa()
 for x in items:
  n=ratings.get(x.get('pagina'),{})
  if x.get('manual_drive'):
   n=nota_id(x.get('manual_imdb') or x.get('imdb_id'))
  x['nota_tmdb']=x.get('nota')
  x['nota']=n.get('nota_imdb')
  x['nota_imdb']=n.get('nota_imdb')
  x['imdb_votos']=n.get('imdb_votos')
  x['imdb_id']=n.get('imdb_id')
 return items

def nota_id(imdb_id):
 if not imdb_id or not DB.exists():return {}
 with closing(db()) as c:
  r=c.execute('SELECT nota,votos FROM notas WHERE imdb_id=?',(imdb_id,)).fetchone()
 return {'imdb_id':imdb_id,'nota_imdb':r[0] if r else None,'imdb_votos':r[1] if r else None}

def metadata(page,data):
 result=dict(data);result['nota_tmdb']=result.get('nota')
 n=mapa().get(page,{})
 if page.startswith('https://drive.google.com/file/d/'):
  n=nota_id(result.get('imdb_id')) or n
 result.update({'nota':n.get('nota_imdb'),'nota_imdb':n.get('nota_imdb'),'imdb_votos':n.get('imdb_votos'),'imdb_id':n.get('imdb_id')})
 return result
