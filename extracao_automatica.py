"""Fila persistente para extrair ZIP/RAR concluídos, sem sobrescrever."""
import sqlite3,threading,time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import extrair_arquivos
ROOT=Path(__file__).resolve().parent
DB=ROOT/'extracoes_automaticas.sqlite3'
LOCK=threading.RLock(); RUNNING={}; POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix='extracao')

def db():
 c=sqlite3.connect(DB,timeout=30)
 c.execute('CREATE TABLE IF NOT EXISTS extracoes(chave TEXT PRIMARY KEY, hash TEXT NOT NULL, caminho TEXT NOT NULL, tamanho INTEGER NOT NULL, modificado INTEGER NOT NULL, estado TEXT NOT NULL, mensagem TEXT NOT NULL)')
 return c

def atualizar(chave,h,path,stat,estado,mensagem):
 with closing(db()) as c:
  c.execute('INSERT OR REPLACE INTO extracoes VALUES(?,?,?,?,?,?,?)',(chave,h,str(path),stat.st_size,stat.st_mtime_ns,estado,mensagem));c.commit()

def worker(chave,h,path,stat):
 try:
  destino=extrair_arquivos.extrair(path)
  estado='concluido';mensagem='Extraído em: '+destino
 except Exception as exc:
  estado='erro';mensagem=str(exc)[:500]
 try:atualizar(chave,h,path,stat,estado,mensagem)
 finally:
  with LOCK:RUNNING.pop(chave,None)

def iniciar(h,indice,path,permitir_retry=False):
 path=Path(path).resolve();st=path.stat();chave=h+':'+str(indice);dest=path.parent/path.stem
 with LOCK:
  if chave in RUNNING:return {'estado':'em_andamento','mensagem':'Extraindo arquivo compactado...'}
  with closing(db()) as c:r=c.execute('SELECT caminho,tamanho,modificado,estado,mensagem FROM extracoes WHERE chave=?',(chave,)).fetchone()
  same=r and r[0]==str(path) and r[1]==st.st_size and r[2]==st.st_mtime_ns
  if same and r[3]=='concluido' and dest.is_dir():return {'estado':'concluido','mensagem':r[4]}
  if same and r[3]=='erro' and not permitir_retry:return {'estado':'erro','mensagem':r[4]}
  if dest.exists():return {'estado':'existente','mensagem':'Pasta de destino já existe; não foi alterada.'}
  atualizar(chave,h,path,st,'em_andamento','Extraindo arquivo compactado...')
  RUNNING[chave]=POOL.submit(worker,chave,h,path,st)
  return {'estado':'em_andamento','mensagem':'Extraindo arquivo compactado...'}

def garantir(torrent,arquivos):
 h=torrent.get('hash','').lower();base=Path(torrent['save_path']).resolve();results=[]
 for n,f in enumerate(arquivos):
  if f.get('progress',0)<1 or not extrair_arquivos.suportado(Path(f.get('name',''))):continue
  try:
   rel=extrair_arquivos.caminho_seguro(f['name']);path=base.joinpath(*rel.parts).resolve()
   if not path.is_relative_to(base) or not path.is_file():raise ValueError('Arquivo compactado não encontrado na pasta do download.')
   results.append(iniciar(h,f.get('index',n),path))
  except Exception as exc:results.append({'estado':'erro','mensagem':str(exc)[:500]})
 if not results:return {'estado':'nenhum','mensagem':''}
 for status in ('erro','em_andamento','existente'):
  for r in results:
   if r['estado']==status:return r
 return {'estado':'concluido','mensagem':'Arquivos compactados extraídos.'}

def status(chave):
 with LOCK:
  if chave in RUNNING:return {'estado':'em_andamento','mensagem':'Extraindo arquivo compactado...'}
 with closing(db()) as c:r=c.execute('SELECT estado,mensagem FROM extracoes WHERE chave=?',(chave,)).fetchone()
 return {'estado':r[0],'mensagem':r[1]} if r else {'estado':'inexistente','mensagem':''}

def status_hash(h):
 with closing(db()) as c:rows=c.execute('SELECT estado,mensagem FROM extracoes WHERE hash=?',(h,)).fetchall()
 for state in ('erro','em_andamento'):
  for r in rows:
   if r[0]==state:return {'estado':r[0],'mensagem':r[1]}
 return {'estado':'concluido','mensagem':'Arquivos compactados extraídos.'} if rows else None

def mapa_status():
 with closing(db()) as c:rows=c.execute('SELECT hash,estado,mensagem FROM extracoes').fetchall()
 result={};rank={'concluido':0,'em_andamento':1,'erro':2}
 for h,state,message in rows:
  old=result.get(h)
  if old is None or rank.get(state,0)>rank.get(old['estado'],0):result[h]={'estado':state,'mensagem':message}
 return result

def limpar_registros_temporarios(h,base):
 base=Path(base).resolve()
 with closing(db()) as c:
  rows=c.execute('SELECT chave,caminho FROM extracoes WHERE hash=?',(h,)).fetchall()
  for chave,path in rows:
   try:
    if Path(path).resolve().is_relative_to(base):c.execute('DELETE FROM extracoes WHERE chave=?',(chave,))
   except (OSError,ValueError):pass
  c.commit()

def aguardar(h):
 # Avoid removing session files while the extraction worker is reading or writing.
 while True:
  with LOCK:jobs=[future for k,future in RUNNING.items() if k.startswith(h+':')]
  if not jobs:return
  for job in jobs:
   try:job.result()
   except Exception:pass
