"""Ponte local experimental para vídeos que o AbyssPlayer entrega no navegador."""
import base64,os,queue,re,secrets,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

BLOCO=512*1024
JS='''async ({url,inicio,fim}) => {
 const r=await fetch(url,{headers:{Range:`bytes=${inicio}-${fim}`}});
 if(r.status!==206) throw Error('O player não retornou o trecho solicitado.');
 const data=new Uint8Array(await r.arrayBuffer());
 let s=''; for(let i=0;i<data.length;i+=32768)s+=String.fromCharCode(...data.subarray(i,i+32768));
 return {data:btoa(s),range:r.headers.get('content-range')};
}'''

class Ponte:
 def __init__(self,pagina,embed,stop):
  self.pagina=pagina;self.embed=embed;self.stop=stop;self.fila=queue.Queue();self.pronto=threading.Event();self.fechando=threading.Event();self.erro=None;self.size=0;self.servidor=None;self.token=secrets.token_urlsafe(24)
  self.thread=threading.Thread(target=self.worker,daemon=True);self.thread.start()
  if not self.pronto.wait(45):self.close();raise TimeoutError('O player alternativo demorou para iniciar.')
  if self.erro:self.close();raise RuntimeError(self.erro)
  ponte=self
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_GET(self):
    if self.path!='/'+ponte.token:self.send_error(404);return
    value=self.headers.get('Range','');m=re.fullmatch(r'bytes=(\d+)-(\d*)',value) if value else None
    if value and not m:self.send_error(416);return
    start=int(m.group(1)) if m else 0;end=min(int(m.group(2)) if m and m.group(2) else ponte.size-1,ponte.size-1)
    if start>=ponte.size or start>end:self.send_error(416);return
    self.send_response(206 if m else 200);self.send_header('Content-Type','video/mp4');self.send_header('Accept-Ranges','bytes');self.send_header('Content-Length',str(end-start+1))
    if m:self.send_header('Content-Range',f'bytes {start}-{end}/{ponte.size}')
    self.end_headers()
    try:
     while start<=end and not ponte.fechando.is_set() and not ponte.stop.is_set():
      # Alguns provedores só atendem intervalos alinhados e de tamanho fixo.
      # Busque um bloco inteiro e entregue apenas a parte solicitada.
      alinhado=(start//BLOCO)*BLOCO
      limite=min(alinhado+BLOCO-1,ponte.size-1)
      dados=ponte.ler(alinhado,limite)
      block=dados[start-alinhado:min(end-alinhado+1,len(dados))]
      if not block:break
      self.wfile.write(block);start+=len(block)
    except (OSError,RuntimeError):self.close_connection=True
  self.servidor=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.servidor.daemon_threads=True
  self.http_thread=threading.Thread(target=self.servidor.serve_forever,daemon=True);self.http_thread.start()
  self.url=f'http://127.0.0.1:{self.servidor.server_port}/{self.token}'

 def worker(self):
  browser=None
  try:
   from playwright.sync_api import sync_playwright
   with sync_playwright() as p:
    chrome=Path(os.environ.get('PROGRAMFILES',r'C:\Program Files'))/'Google'/'Chrome'/'Application'/'chrome.exe'
    edge=Path(os.environ.get('PROGRAMFILES(X86)',r'C:\Program Files (x86)'))/'Microsoft'/'Edge'/'Application'/'msedge.exe'
    exe=next((x for x in (chrome,edge) if x.is_file()),None)
    if not exe:raise RuntimeError('Chrome ou Edge é necessário para o player alternativo.')
    browser=p.chromium.launch(executable_path=str(exe),headless=True)
    context=browser.new_context();page=context.new_page();page.goto(self.pagina,wait_until='domcontentloaded',timeout=25000)
    page.evaluate('(u)=>{let f=document.createElement("iframe");f.src=u;document.body.prepend(f)}',self.embed)
    end=time.monotonic()+25;frame=None;src=''
    while time.monotonic()<end and not self.stop.is_set():
     frame=next((f for f in page.frames if 'player.abyssplayer.com' in f.url),None)
     if frame:
      try:src=frame.evaluate("()=>document.querySelector('video')?.currentSrc||''")
      except Exception:pass
     if src:break
     page.wait_for_timeout(500)
    if not src:raise RuntimeError('O player alternativo não disponibilizou o vídeo.')
    result=frame.evaluate(JS,{'url':src,'inicio':0,'fim':BLOCO-1});m=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',result.get('range') or '')
    if not m:raise RuntimeError('O player alternativo não informou o tamanho do vídeo.')
    self.size=int(m.group(3));self.pronto.set()
    while not self.fechando.is_set() and not self.stop.is_set():
     try:job=self.fila.get(timeout=.25)
     except queue.Empty:continue
     inicio,fim,reply=job
     try:
      result=frame.evaluate(JS,{'url':src,'inicio':inicio,'fim':fim});raw=base64.b64decode(result['data'],validate=True)
      if len(raw)!=fim-inicio+1:raise ValueError('Trecho de vídeo incompleto.')
      reply.put((raw,None))
     except Exception as exc:reply.put((None,str(exc)[:200]))
    browser.close();browser=None
  except Exception as exc:self.erro='Falha no player alternativo: '+str(exc)[:180]
  finally:self.pronto.set()

 def ler(self,inicio,fim):
  if self.erro:raise RuntimeError(self.erro)
  reply=queue.Queue(maxsize=1);self.fila.put((inicio,fim,reply))
  try:data,erro=reply.get(timeout=30)
  except queue.Empty:raise RuntimeError('Tempo limite ao ler o vídeo do player alternativo.')
  if erro:raise RuntimeError(erro)
  return data

 def close(self):
  self.fechando.set()
  if self.servidor:self.servidor.shutdown();self.servidor.server_close()
  if self.thread.is_alive():self.thread.join(timeout=15)
