"""Consulta limitada e assíncrona dos nomes de arquivos de magnets no qBittorrent."""
import json, re, threading, time
from concurrent.futures import ThreadPoolExecutor

LOCK=threading.Lock()
CACHE={}
PENDENTES=set()
POOL=ThreadPoolExecutor(max_workers=3,thread_name_prefix='formato-torrent')
CTX={}
EXTENSOES={'mkv','mp4','m4v','mov','avi','webm'}

def configurar(api,api_lock):
 CTX.update(api=api,api_lock=api_lock)

def formatos_arquivos(files):
 encontrados=set()
 for item in files:
  if not isinstance(item,dict):continue
  caminho=item.get('path') or item.get('name') or ''
  if not isinstance(caminho,str):continue
  nome=caminho.replace('\\','/').rsplit('/',1)[-1]
  ext=nome.rsplit('.',1)[-1].lower() if '.' in nome else ''
  if ext in EXTENSOES:encontrados.add(ext.upper())
 return ' / '.join(sorted(encontrados))

def consultar_api(caminho,params):
 with CTX['api_lock']:return CTX['api'](caminho,params)

def worker(h,link):
 formato='';iniciado=False
 try:
  deadline=time.monotonic()+30
  while time.monotonic()<deadline:
   result=json.loads(consultar_api('torrents/fetchMetadata',{'source':link}));iniciado=True
   info=result.get('info') if isinstance(result,dict) else None
   if isinstance(info,dict) and isinstance(info.get('files'),list):
    formato=formatos_arquivos(info['files']);break
   time.sleep(2)
  else:
   if iniciado:
    try:consultar_api('torrents/cancelFetchMetadata',{'source':link})
    except Exception:pass
 except Exception:pass
 finally:
  with LOCK:
   CACHE[h]={'formato':formato,'expira':time.monotonic()+(3600 if formato else 180)}
   PENDENTES.discard(h)

def consultar(items):
 now=time.monotonic();out={};tarefas=[]
 with LOCK:
  for x in items:
   h=x.get('hash','');link=x.get('link','')
   if x.get('direto') or x.get('formato_video') or not re.fullmatch(r'[0-9a-f]{40}',h) or not link.startswith('magnet:?'):continue
   saved=CACHE.get(h)
   if saved and saved['expira']>now:
    out[h]={'formato_estado':'pronto' if saved['formato'] else 'indisponivel','formato_video':saved['formato']};continue
   out[h]={'formato_estado':'consultando','formato_video':''}
   if h not in PENDENTES and len(PENDENTES)<12:
    PENDENTES.add(h);tarefas.append((h,link))
  if len(CACHE)>20000:
   for h in list(CACHE):
    if CACHE[h]['expira']<=now:CACHE.pop(h,None)
 for h,link in tarefas:POOL.submit(worker,h,link)
 return out
