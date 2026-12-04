"""Verifica magnets em lotes e conserva o resultado para revisão manual."""
import json, msvcrt, sqlite3, sys, time, urllib.parse
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import deduplicar, torrent_seeds

ROOT=Path(__file__).resolve().parent
DB=ROOT/'revisao_seeds.sqlite3'
CAT=ROOT/'progresso_torrents.sqlite3'
INTERVALO=24*3600

class Conexao(sqlite3.Connection):
 def __exit__(self,*args):
  try:return super().__exit__(*args)
  finally:self.close()

def db():
 c=sqlite3.connect(DB,timeout=30,factory=Conexao)
 c.execute('CREATE TABLE IF NOT EXISTS resultados(hash TEXT PRIMARY KEY,seeds INTEGER,verificado REAL NOT NULL,zeros INTEGER NOT NULL DEFAULT 0,respostas INTEGER NOT NULL DEFAULT 0)')
 if 'leechers' not in {r[1] for r in c.execute('PRAGMA table_info(resultados)')}:
  try:c.execute('ALTER TABLE resultados ADD COLUMN leechers INTEGER')
  except sqlite3.OperationalError:
   if 'leechers' not in {r[1] for r in c.execute('PRAGMA table_info(resultados)')}:raise
 c.execute('CREATE TABLE IF NOT EXISTS estado(chave TEXT PRIMARY KEY,valor TEXT NOT NULL)')
 return c

def log(*args):print(time.strftime('%Y-%m-%d %H:%M:%S'),*args,flush=True)

def hash_link(link):
 import catalogo_celular as c
 fixed=c.corrigir_magnet(link);h=deduplicar.identificador(fixed)
 if h:return h
 for xt in urllib.parse.parse_qs(urllib.parse.urlsplit(fixed).query).get('xt',[]):
  if xt.lower().startswith('urn:btmh:1220') and len(xt)==13+64:
   h=xt[13:].lower()
   if all(v in '0123456789abcdef' for v in h):return h[:40]
 return ''

def fontes(link):
 import catalogo_celular as c
 q=urllib.parse.parse_qs(urllib.parse.urlsplit(c.corrigir_magnet(link)).query);found=set()
 for tr in q.get('tr',[]):
  try:
   u=urllib.parse.urlsplit(tr);v=(u.hostname,u.port or 80)
   if u.scheme=='udp' and v in torrent_seeds.TRACKERS:found.add(v)
  except ValueError:pass
 return found

def ciclo():
 with sqlite3.connect(CAT,timeout=60) as c:links=c.execute("SELECT DISTINCT link FROM links WHERE link LIKE 'magnet:?%'").fetchall()
 grupos={}
 for (link,) in links:
  h=hash_link(link);trackers=fontes(link)
  if h:grupos.setdefault(h,set()).update(trackers)
 now=time.time()
 with db() as c:
  checked={h:(t,s,l) for h,t,s,l in c.execute('SELECT hash,verificado,seeds,leechers FROM resultados')}
 todo=[(h,trs) for h,trs in grupos.items() if checked.get(h,(0,None,None))[0]<now-INTERVALO or (checked.get(h,(0,None,None))[1]==0 and checked[h][2] is None)]
 log('Magnets verificáveis:',len(grupos),'pendentes:',len(todo))
 with db() as c:c.execute("INSERT OR REPLACE INTO estado VALUES ('total',?)",(str(len(todo)),));c.execute("INSERT OR REPLACE INTO estado VALUES ('processados','0')")
 processed=0
 for start in range(0,len(todo),60):
  batch=todo[start:start+60];jobs=[]
  for host,port in torrent_seeds.TRACKERS:
   ids=[h for h,trs in batch if (host,port) in trs]
   if ids:jobs.append((host,port,ids))
  values={h:[] for h,_ in batch}
  def verificar(job):
   try:return torrent_seeds.scrape_detalhes(*job)
   except (OSError,ValueError):return {}
  with ThreadPoolExecutor(max_workers=3) as pool:
   for task in as_completed([pool.submit(verificar,j) for j in jobs]):
    for h,n in task.result().items():values[h].append(n)
  now=time.time()
  with db() as c:
   for h,_ in batch:
    v=values[h];seed=max(x['seeds'] for x in v) if v else None;leechers=max(x['leechers'] for x in v) if v else None
    previous=c.execute('SELECT zeros,verificado FROM resultados WHERE hash=?',(h,)).fetchone()
    if seed==0:
     zeros=(previous[0] if previous else 0)+(1 if not previous or previous[0]==0 or now-previous[1]>=INTERVALO else 0)
    else:zeros=0
    c.execute('INSERT OR REPLACE INTO resultados(hash,seeds,verificado,zeros,respostas,leechers) VALUES (?,?,?,?,?,?)',(h,seed,now,zeros,len(v),leechers))
   processed+=len(batch);c.execute("INSERT OR REPLACE INTO estado VALUES ('processados',?)",(str(processed),))
  log('Verificados:',processed,'/',len(todo),'| zero:',sum(1 for v in values.values() if v and max(x['seeds'] for x in v)==0),'| sem resposta:',sum(1 for v in values.values() if not v))
  time.sleep(2)
 log('Rodada concluída; próxima verificação em 24 horas.')

def main():
 with (ROOT/'revisao_seeds.lock').open('a+b') as lock:
  lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
  try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:log('Verificação já está em execução.');return
  while True:
   try:ciclo()
   except Exception as e:log('Erro na verificação:',type(e).__name__,str(e)[:200])
   time.sleep(3600)

if __name__=='__main__':main()
