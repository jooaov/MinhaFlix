"""Fonte piloto FilmeFlix para Ilhados com a Sogra."""
import hashlib,json,re,urllib.parse,urllib.request,urllib.error,time,subprocess,os,shutil,threading,queue
from pathlib import Path
import filmeflix_extrator as extrator
import coletar_filmeflix as catalogo
import abyss_browser
ROOT=Path(__file__).resolve().parent
INDEX=ROOT/'filmeflix_teste.json'

def dados():return json.loads(INDEX.read_text(encoding='utf8')) if INDEX.exists() else None

def titulos():
 with catalogo.db() as c:
  rows=c.execute("SELECT t.pagina,t.nome,t.imagem,t.tipo FROM titulos t WHERE t.tipo='movie' OR EXISTS (SELECT 1 FROM episodios e WHERE e.pagina=t.pagina) ORDER BY t.pagina").fetchall()
  tem_catalogo=bool(c.execute('SELECT 1 FROM titulos LIMIT 1').fetchone())
 if not rows and not tem_catalogo:
  d=dados();rows=[(d['pagina'],d['nome'],d['imagem'],'tv')] if d and d.get('episodios') else []
 return [{'id':'filmeflix-titulo:'+hashlib.sha256(page.encode()).hexdigest(),'nome':nome,'idioma':'','qualidade':'','formato':'','episodio':'','tamanho':'','pagina':page,'fonte':'FilmeFlix','imagem':image,'versao':'','hash':'','link':'','direto':True,'filmeflix_titulo':True,'tipo':tipo,'generos':[],'genero_ids':[]} for page,nome,image,tipo in rows]

def titulo():
 d=dados();return next((x for x in titulos() if d and x['pagina']==d['pagina']),None)

def episodios(pagina):
 with catalogo.db() as c:
  row=c.execute('SELECT nome,imagem,tipo FROM titulos WHERE pagina=?',(pagina,)).fetchone()
  eps=c.execute('SELECT url,temporada,numero FROM episodios WHERE pagina=? ORDER BY temporada,numero',(pagina,)).fetchall()
  players={}
  for url,numero,provedor,label in c.execute('SELECT url,numero,provedor,nome FROM players WHERE url IN (SELECT url FROM episodios WHERE pagina=?) OR url=? ORDER BY numero',(pagina,pagina)):
   players.setdefault(url,[]).append((numero,provedor,label))
  verificadas={r[0] for r in c.execute("SELECT url FROM players_verificados WHERE estado='ok' AND (url IN (SELECT url FROM episodios WHERE pagina=?) OR url=?)",(pagina,pagina))}
 if not row:
  d=dados()
  if not d or pagina!=d['pagina']:return []
  row=(d['nome'],d['imagem'],'tv');eps=[(e['url'],e['temporada'],e['numero']) for e in d['episodios']]
 nome,image,tipo=row
 if tipo=='movie':eps=[(pagina,0,0)]
 out=[]
 for url,t,n in eps:
  opcoes=players.get(url,[])
  if not opcoes and url not in verificadas:opcoes=[('1','','')]
  for numero,provedor,label in opcoes:
   key='filmeflix:'+url+':'+numero
   out.append({'id':hashlib.sha256(key.encode()).hexdigest(),'nome':nome,'idioma':'Legendado' if 'legend' in label.lower() else 'Dublado','qualidade':'','formato':'MP4','episodio':f'T{t:02} E{n:03}' if t else '','tamanho':'','pagina':pagina,'fonte':'FilmeFlix','provedor':provedor,'filmeflix_player':numero if provedor else '', 'imagem':image,'versao':key,'hash':hashlib.sha1(key.encode()).hexdigest(),'link':'','direto':True,'filmeflix_url':url,'temporada':t,'numero':n,'tipo':tipo})
 return out

def localizar(ident,por_hash=False):
 with catalogo.db() as c:
  rows=c.execute("SELECT e.url,e.pagina FROM episodios e UNION ALL SELECT pagina,pagina FROM titulos WHERE tipo='movie'").fetchall()
  extras={}
  for url,numero in c.execute('SELECT url,numero FROM players'):extras.setdefault(url,[]).append(numero)
 for url,pagina in rows:
  for numero in set(['1']+extras.get(url,[])):
   key='filmeflix:'+url+':'+numero
   value=hashlib.sha1(key.encode()).hexdigest() if por_hash else hashlib.sha256(key.encode()).hexdigest()
   if value==ident:return next((x for x in episodios(pagina) if (x['hash'] if por_hash else x['id'])==ident),None)
 d=dados()
 if d:
  return next((x for x in episodios(d['pagina']) if (x['hash'] if por_hash else x['id'])==ident),None)
 return None

def localizar_id(ident):return localizar(ident)
def localizar_hash(ident):return localizar(ident,True)

def destino(item,base):
 nome=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',item['nome']).strip(' .')[:90] or 'FilmeFlix'
 if item['temporada']:
  return Path(base)/'FilmeFlix'/nome/f"{nome} - S{item['temporada']:02}E{item['numero']:03}.mp4"
 return Path(base)/'FilmeFlix'/nome/(nome+'.mp4')

def verificar_segmentos(url,lines,headers,stop):
 segmentos=[urllib.parse.urljoin(url,x.strip()) for x in lines if x.strip() and not x.startswith('#')]
 if not segmentos:raise ValueError('A fonte não informou segmentos de vídeo.')
 for segmento in segmentos[:3]:
  for tentativa in range(2):
   if stop.is_set():raise InterruptedError()
   try:
    request=urllib.request.Request(segmento,headers=dict(headers,Range='bytes=0-1023'))
    with urllib.request.urlopen(request,timeout=10) as resposta:
     if not resposta.read(1):raise OSError('Segmento vazio')
    break
   except (OSError,urllib.error.URLError):
    if tentativa==1:raise RuntimeError('O servidor de vídeo está indisponível ou não entrega os trechos do episódio. Tente outra fonte ou novamente mais tarde.')
    if stop.wait(2):raise InterruptedError()

def tarefa(item,base,stop,shared):
 h=item['hash'];work=ROOT/'player_cache'/'animefire'/h;out=destino(item,base);tmp=None;ponte=None
 try:
  options=extrator.opcoes(item['filmeflix_url']);stream=None;erro_fonte=None
  if item.get('filmeflix_player'):
   options=[o for o in options if o.get('numero')==item['filmeflix_player']]
   if not options:raise ValueError('Este player não está mais disponível nesta página; atualize as fontes do título.')
  for option in options:
   try:
    candidato=extrator.fonte(item['filmeflix_url'],option)
    if item.get('provedor') and candidato.get('provedor')!=item['provedor']:raise ValueError('O player mudou nesta página; atualize as fontes do título.')
    if candidato.get('provedor')=='AbyssPlayer':
     ponte=abyss_browser.Ponte(item['filmeflix_url'],candidato['embed'],stop);u=ponte.url
     probe=subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','json',u],capture_output=True,timeout=45,creationflags=0x08000000 if os.name=='nt' else 0,check=True)
     duration=float(json.loads(probe.stdout)['format']['duration'])
     if duration<=0:raise ValueError('Duração do vídeo indisponível.')
     stream=candidato;break
    u=candidato['url'];headers={'User-Agent':'Mozilla/5.0','Referer':candidato['referer'],'Origin':'https://vidmoly.org'}
    def get(url):
     with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=20) as r:return r.read(3_000_000).decode('utf8','replace')
    lines=get(u).splitlines()
    if any(x.startswith('#EXT-X-STREAM-INF') for x in lines):
     idx=next(i for i,x in enumerate(lines) if x.startswith('#EXT-X-STREAM-INF'));u=urllib.parse.urljoin(u,next(x.strip() for x in lines[idx+1:] if x.strip() and not x.startswith('#')));lines=get(u).splitlines()
    if '#EXT-X-ENDLIST' not in lines or any(x.startswith('#EXT-X-KEY') for x in lines):raise ValueError('Transmissão protegida ou incompleta.')
    duration=sum(float(x.split(':',1)[1].split(',')[0]) for x in lines if x.startswith('#EXTINF:'))
    if duration<=0:raise ValueError('Duração do vídeo indisponível.')
    verificar_segmentos(u,lines,headers,stop);stream=candidato;break
   except InterruptedError:raise
   except (ValueError,RuntimeError,OSError,StopIteration) as exc:
    if ponte:ponte.close();ponte=None
    if erro_fonte is None or isinstance(exc,RuntimeError):erro_fonte=exc
  if not stream:
   if erro_fonte and 'não entrega' in str(erro_fonte):raise erro_fonte
   raise ValueError('Nenhum servidor de vídeo suportado e disponível para este episódio.')
  work.mkdir(parents=True,exist_ok=True);out.parent.mkdir(parents=True,exist_ok=True)
  if out.exists():raise ValueError('Arquivo de destino já existe.')
  tmp=work/'filmeflix.mp4'
  cmd=['ffmpeg','-nostdin','-y','-v','error','-rw_timeout','15000000']
  if stream.get('provedor')!='AbyssPlayer':cmd+=['-headers','User-Agent: Mozilla/5.0\r\nReferer: '+stream['referer']+'\r\nOrigin: https://vidmoly.org\r\n']
  cmd+=['-i',u,'-c','copy']
  if item.get('stream_experimental'):
   cmd+=['-f','hls','-hls_time','6','-hls_list_size','0','-hls_playlist_type','event','-hls_flags','temp_file','-hls_segment_filename',str(work/'%06d.ts'),'-progress','pipe:1',str(work/'local.m3u8')]
  else:cmd+=['-movflags','+faststart','-progress','pipe:1',str(tmp)]
  proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=0x08000000 if os.name=='nt' else 0)
  saida=queue.Queue()
  def ler_saida():
   for line in proc.stdout:saida.put(line)
  threading.Thread(target=ler_saida,daemon=True).start();ultima=time.monotonic();ultimo_tempo=-1
  while True:
   if stop.is_set():proc.terminate();proc.wait(timeout=10);raise InterruptedError()
   try:line=saida.get(timeout=1)
   except queue.Empty:
    if proc.poll() is not None:break
    if time.monotonic()-ultima>60:
     proc.terminate();proc.wait(timeout=10);raise RuntimeError('O servidor de vídeo parou de enviar dados. Tente outra fonte ou novamente mais tarde.')
    continue
   if line.startswith(b'out_time_us='):
    try:
     tempo=int(line.split(b'=')[1]);shared.salvar(h,'downloading',min(.98,tempo/1e6/duration*.98))
     if tempo>ultimo_tempo:ultima=time.monotonic();ultimo_tempo=tempo
    except ValueError:pass
  if proc.returncode:raise RuntimeError('Falha ao baixar a transmissão.')
  if stop.is_set():raise InterruptedError()
  if item.get('stream_experimental'):
   cmd=['ffmpeg','-nostdin','-y','-v','error','-allowed_extensions','ALL','-protocol_whitelist','file,crypto,data','-i',str(work/'local.m3u8'),'-c','copy','-movflags','+faststart',str(tmp)]
   proc=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x08000000 if os.name=='nt' else 0)
   while proc.poll() is None:
    if stop.wait(.5):proc.terminate();proc.wait(timeout=10);raise InterruptedError()
   if proc.returncode:raise RuntimeError('Falha ao preparar o arquivo final.')
   if stop.is_set():raise InterruptedError()
  partial=out.with_suffix('.mp4.part');shutil.copyfile(tmp,partial)
  if out.exists():partial.unlink();raise ValueError('Arquivo de destino já existe.')
  os.rename(partial,out);shared.salvar(h,'complete',1)
 except InterruptedError:shared.salvar(h,'pausedDL',shared.estado().get(h,{}).get('progress',0))
 except Exception as exc:shared.salvar(h,'error',shared.estado().get(h,{}).get('progress',0),str(exc))
 finally:
  if ponte:ponte.close()
  if tmp and tmp.exists():tmp.unlink()
  with shared.LOCK:shared.RUNNING.pop(h,None)
