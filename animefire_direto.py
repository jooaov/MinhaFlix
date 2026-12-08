"""Downloads diretos AnimeFire: índice local e segmentos retomáveis."""
import hashlib, json, os, re, shutil, sqlite3, subprocess, threading, time, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing
import animefire_catalogo as catalogo
import filmeflix_direto
import embedy_direto
import redecanais_direto
import filmes_manuais_drive
import torrent_hls

ROOT=Path(__file__).resolve().parent
INDEX=ROOT/'black_clover_animefire.json'
DB=ROOT/'animefire_downloads.sqlite3'
PAGE='https://animefire.one/anime/lz78h__iYFA'
HEADERS={'User-Agent':'Mozilla/5.0','Referer':'https://animefire.one/','Origin':'https://animefire.one'}
LOCK=threading.RLock()
RUNNING={}
MAX_POR_EPISODIO=4
LIMITE_REQUISICOES=threading.BoundedSemaphore(8)

def db():
 c=sqlite3.connect(DB,timeout=30)
 c.execute('CREATE TABLE IF NOT EXISTS downloads (hash TEXT PRIMARY KEY, estado TEXT NOT NULL, progresso REAL NOT NULL DEFAULT 0, erro TEXT NOT NULL DEFAULT "")')
 return c

def fallback_black():
 if not INDEX.exists():return None
 data=json.loads(INDEX.read_text(encoding='utf-8-sig'))
 return {'id':'lz78h__iYFA','nome':'Black Clover','imagem':'https://image.tmdb.org/t/p/w500/saBOD4n0DuYaf9EHvBE3NRtuye.jpg','total':len(data['episodios'])}

def titulo_item(t):
 return {'id':'animefire-titulo:'+t['id'],'nome':t['nome'],'idioma':'','qualidade':'','formato':'','episodio':'','tamanho':'','pagina':'https://animefire.one/anime/'+t['id'],'fonte':'AnimeFire','imagem':t.get('imagem',''),'versao':'','hash':'','link':'','direto':True,'animefire_titulo':True,'anime_id':t['id'],'nota':t.get('nota'),'data':t.get('data'),'tipo':'tv','generos':t.get('generos',[]),'genero_ids':[]}

def opcoes(t,ep):
 result=[];a=(ep.get('audio') or '').lower()
 audios=[x for x in ('dublado','legendado') if x in a] or ['dublado','legendado']
 for audio in audios:
  key='animefire:'+ep['id']+':'+audio
  season=ep.get('season') or 1;number=ep.get('number') or 1
  result.append({'id':hashlib.sha256(key.encode()).hexdigest(),'nome':t['nome'],'idioma':audio.title(),'qualidade':'','formato':'MP4','episodio':f"T{season:02} E{number:03} — {ep.get('title') or ''}",'tamanho':'','pagina':'https://animefire.one/anime/'+t['id'],'fonte':'AnimeFire','imagem':t.get('imagem',''),'versao':key,'hash':hashlib.sha1(key.encode()).hexdigest(),'link':'','direto':True,'episode_id':ep['id'],'anime_id':t['id'],'temporada':season,'numero':number,'audio':audio})
 return result

def episodios_pagina(pagina):
 if pagina.startswith('https://filmeflix.surf/'):return filmeflix_direto.episodios(pagina)
 aid=catalogo.slug_id(pagina)
 if not aid:return []
 title=catalogo.title(aid)
 if title:eps=catalogo.episodes(aid)
 elif aid=='lz78h__iYFA' and INDEX.exists():
  title=fallback_black();eps=json.loads(INDEX.read_text(encoding='utf-8-sig'))['episodios']
 else:return []
 return [o for e in eps for o in opcoes(title,e)]

def localizar_id(item_id):
 found=embedy_direto.localizar(item_id)
 if found:return found
 found=redecanais_direto.localizar(item_id)
 if found:return found
 found=filmeflix_direto.localizar_id(item_id)
 if found:return found
 for col in ('dub_id','leg_id'):
  match=catalogo.find(col,item_id)
  if match:
   t,ep=match
   return next((o for o in opcoes(t,ep) if o['id']==item_id),None)
 return next((x for x in episodios_pagina(PAGE) if x['id']==item_id),None)

def localizar_hash(h):
 found=embedy_direto.localizar(h,por_hash=True)
 if found:return found
 found=redecanais_direto.localizar(h,por_hash=True)
 if found:return found
 found=filmeflix_direto.localizar_hash(h)
 if found:return found
 for col in ('dub_hash','leg_hash'):
  match=catalogo.find(col,h)
  if match:
   t,ep=match
   return next((o for o in opcoes(t,ep) if o['hash']==h),None)
 return next((x for x in episodios_pagina(PAGE) if x['hash']==h),None)

def listar():
 titles=catalogo.titles()
 with closing(catalogo.db()) as c:com_episodios={r[0] for r in c.execute('SELECT DISTINCT anime_id FROM episodios')}
 titles=[t for t in titles if t.get('id') in com_episodios]
 if not any(x['id']=='lz78h__iYFA' for x in titles):
  black=fallback_black()
  if black and black.get('total',0)>0:titles.append(black)
 items=[titulo_item(t) for t in titles]
 items.extend(filmeflix_direto.titulos())
 titulos_embedy=embedy_direto.listar()
 items.extend(titulos_embedy)
 hashes_embedy={item['hash'] for item in titulos_embedy}
 for h in estado():
  if h in hashes_embedy:continue
  item=localizar_hash(h)
  if item:items.append(item)
 return items

def estado():
 with closing(db()) as c:
  return {h:{'hash':h,'state':s,'progress':p,'erro':e,'direto':True} for h,s,p,e in c.execute('SELECT hash,estado,progresso,erro FROM downloads')}


def salvar(h,state,progress,error=''):
 with closing(db()) as c:
  c.execute('INSERT OR REPLACE INTO downloads VALUES (?,?,?,?)',(h,state,progress,error[:500]));c.commit()

def obter(url):
 if urllib.parse.urlparse(url).scheme!='https':raise ValueError('Endereço de vídeo inválido')
 req=urllib.request.Request(url,headers=HEADERS)
 for attempt in range(3):
  try:
   with LIMITE_REQUISICOES:
    with urllib.request.urlopen(req,timeout=35) as r:return r.read()
  except (urllib.error.URLError,TimeoutError,OSError) as exc:
   if isinstance(exc,urllib.error.HTTPError) and exc.code not in (429,500,502,503,504):raise
   if attempt==2:raise
   time.sleep(1+attempt*2)

def destino(item,base):
 if item.get('manual_drive'):return filmes_manuais_drive.destino(item,base)
 if item.get('filmeflix_url') or item.get('redecanais_url') or item.get('embedy_url'):return filmeflix_direto.destino(item,base)
 title=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',item['nome']).strip(' .')[:90] or 'Anime'
 if item.get('anime_id')!='lz78h__iYFA':title+=' ['+item['anime_id']+']'
 folder=Path(base)/'AnimeFire'/title
 return folder / f"{title} - S{item['temporada']:02}E{item['numero']:03} - {item['audio']}.mp4"

def tarefa(item,base,stop):
 h=item['hash'];work=ROOT/'player_cache'/'animefire'/h
 try:
  ep=json.loads(obter('https://api.animefire.one/episode/'+item['episode_id']+'?v=3'))['data']
  stream=next((x for x in ep['streams'] if x.get('audio')==item['audio'] and x.get('url') and not x.get('is_offline')),None)
  if not stream:raise ValueError('Áudio indisponível no AnimeFire.')
  url=stream['url']; lines=obter(url).decode('utf-8-sig').splitlines()
  if any('#EXT-X-STREAM-INF' in x for x in lines):
   i=next(i for i,x in enumerate(lines) if x.startswith('#EXT-X-STREAM-INF'))
   url=urllib.parse.urljoin(url,next(x.strip() for x in lines[i+1:] if x.strip() and not x.startswith('#')))
   lines=obter(url).decode('utf-8-sig').splitlines()
  if not lines or lines[0]!='#EXTM3U' or any(x.startswith('#EXT-X-KEY') for x in lines):raise ValueError('Formato de transmissão não suportado.')
  segments=[x.strip() for x in lines if x.strip() and not x.startswith('#')]
  mapline=next((x for x in lines if x.startswith('#EXT-X-MAP:')),None)
  match=re.search(r'URI="([^"]+)"',mapline or '')
  if not segments or not match or '#EXT-X-ENDLIST' not in lines:raise ValueError('Lista de segmentos não suportada.')
  signature=hashlib.sha256(('\n'.join(segments)+'\n'+match.group(1)).encode()).hexdigest()
  work.mkdir(parents=True,exist_ok=True)
  sig=work/'signature'
  if sig.exists() and sig.read_text()!=signature:raise ValueError('A lista de segmentos mudou; exclua o download e inicie novamente.')
  sig.write_text(signature)
  def fetch_file(remote,path):
   if path.is_file() and path.stat().st_size>0:return
   if stop.is_set():raise InterruptedError()
   payload=obter(urllib.parse.urljoin(url,remote))
   if not payload:raise ValueError('Segmento vazio')
   temp=path.with_suffix('.part');temp.write_bytes(payload);os.replace(temp,path)
  # Keep original timing and discontinuities; only rewrite references to local files.
  playlist=[];j=0
  for line in lines:
   if line.startswith('#EXT-X-MAP:'):playlist.append('#EXT-X-MAP:URI="init.mp4"')
   elif line and not line.startswith('#'):
    playlist.append(f'{j:06}.m4s');j+=1
   else:playlist.append(line)
  manifest=work/'local.m3u8'; temporary=work/'manifest.part'
  temporary.write_text('\n'.join(playlist)+'\n',encoding='utf8');os.replace(temporary,manifest)
  fetch_file(match.group(1),work/'init.mp4')
  # Batches preserve priority for the beginning, letting playback start promptly.
  with ThreadPoolExecutor(max_workers=MAX_POR_EPISODIO) as pool:
   for first in range(0,len(segments),MAX_POR_EPISODIO):
    if stop.is_set():raise InterruptedError()
    batch=[pool.submit(fetch_file,segments[n],work/f'{n:06}.m4s') for n in range(first,min(first+MAX_POR_EPISODIO,len(segments)))]
    for job in batch:job.result()
    if stop.is_set():raise InterruptedError()
    done=min(first+len(batch),len(segments))
    salvar(h,'downloading',min(.98,done/len(segments)*.98))
  if stop.is_set():raise InterruptedError()
  out=destino(item,base);out.parent.mkdir(parents=True,exist_ok=True)
  if out.exists():raise ValueError('Já existe arquivo de destino; ele foi preservado.')
  temp=work/'final.mp4'
  cmd=['ffmpeg','-nostdin','-y','-v','error','-allowed_extensions','ALL','-protocol_whitelist','file,crypto,data','-i',str(work/'local.m3u8'),'-c','copy','-movflags','+faststart',str(temp)]
  p=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,creationflags=0x08000000 if os.name=='nt' else 0)
  while p.poll() is None:
   if stop.wait(.5):p.terminate();p.wait();raise InterruptedError()
  err=p.stderr.read().decode('utf8','replace')[-400:]
  if p.returncode:raise RuntimeError('Falha ao preparar MP4: '+err)
  if stop.is_set():raise InterruptedError()
  # Copy to a temporary file in the destination volume before atomic final rename.
  tmp=out.with_suffix('.mp4.part');shutil.copyfile(temp,tmp)
  if out.exists():raise ValueError('O arquivo de destino passou a existir; ele foi preservado.')
  os.rename(tmp,out)
  salvar(h,'complete',1)
  # Keep segments until the server restarts, so an active HLS player can finish.
 except InterruptedError:
  atual=estado().get(h,{});salvar(h,'pausedDL',atual.get('progress',0))
 except Exception as exc:
  atual=estado().get(h,{});salvar(h,'error',atual.get('progress',0),str(exc))
 finally:
  with LOCK:RUNNING.pop(h,None)

def iniciar(item,base):
 h=item['hash']
 with LOCK:
  if h in RUNNING:raise ValueError('Este episódio já está baixando.')
  if destino(item,base).exists():raise ValueError('Este episódio já está baixado.')
  old=estado().get(h,{})
  stop=threading.Event();RUNNING[h]=stop
  salvar(h,'downloading',old.get('progress',0))
  if item.get('manual_drive'):threading.Thread(target=filmes_manuais_drive.baixar,args=(item,base,stop,__import__(__name__)),daemon=True).start()
  elif item.get('filmeflix_url') or item.get('redecanais_url') or item.get('embedy_url'):threading.Thread(target=filmeflix_direto.tarefa,args=(item,base,stop,__import__(__name__)),daemon=True).start()
  else:threading.Thread(target=tarefa,args=(item,base,stop),daemon=True).start()

def controlar(item,base,acao):
 h=item['hash']
 with LOCK:
  stop=RUNNING.get(h)
  if acao=='pausar':
   if stop:stop.set()
   else:
    old=estado().get(h)
    if not old:raise ValueError('Download não encontrado')
    if old['state']=='complete':raise ValueError('O download já foi concluído.')
    salvar(h,'pausedDL',old['progress'])
  elif acao=='continuar':
   if stop:raise ValueError('Aguarde a pausa terminar')
   iniciar(item,base)
  elif acao=='excluir':
   if stop:raise ValueError('Pause o download e aguarde antes de excluir.')
   p=destino(item,base)
   if p.is_file():p.unlink()
   if item.get('manual_drive'):p.with_suffix('.part').unlink(missing_ok=True)
   shutil.rmtree(ROOT/'player_cache'/'animefire'/h,ignore_errors=True)
   with closing(db()) as c:c.execute('DELETE FROM downloads WHERE hash=?',(h,));c.commit()
  else:raise ValueError('Ação inválida')

def biblioteca(items,base,player):
 result=[]; status=estado()
 with closing(player.db()) as c:hist={x[0]:{'posicao':x[1],'duracao':x[2],'atualizado':x[3]} for x in c.execute('SELECT id,posicao,duracao,atualizado FROM historico')}
 for x in items:
  if not x.get('direto') or status.get(x['hash'],{}).get('state')!='complete':continue
  path=destino(x,base).resolve();root=Path(base).resolve()
  if not path.is_relative_to(root) or not path.is_file():continue
  vid=hashlib.sha256(('animefire\n'+x['hash']).encode()).hexdigest()
  with player.LOCK:player.VIDEOS[vid]={'path':path,'base':root,'hash':x['hash'],'original':str(path),'direto':True,'titulo':x['nome'],'pagina':x['pagina'],'fonte':x['fonte'],'imagem':x['imagem'],'episodio':x['episodio'],'arquivo':path.name}
  result.append({'id':vid,'titulo':x['nome'],'pagina':x['pagina'],'fonte':x['fonte'],'provedor':x.get('provedor',''),'imagem':x['imagem'],'episodio':x['episodio'],'arquivo':path.name,'hash':x['hash'],'historico':hist.get(vid),'direto':True,'streaming':False})
 with closing(player.db()) as c:
  for v in result:
   if v['historico']:c.execute('INSERT OR IGNORE INTO historico_contexto VALUES (?,?,?,?,?,?,?,?)',(v['id'],v['titulo'],v['pagina'],v['fonte'],v['imagem'],v['episodio'],v['arquivo'],v['hash']))
  c.commit()
 return result

def recuperar():
 with closing(db()) as c:
  c.execute("UPDATE downloads SET estado='pausedDL' WHERE estado='downloading'");c.commit()
  completos=[row[0] for row in c.execute("SELECT hash FROM downloads WHERE estado='complete'")]
 for h in completos:
  if re.fullmatch('[0-9a-f]{40}',h):shutil.rmtree(ROOT/'player_cache'/'animefire'/h,ignore_errors=True)


def reserva_local(work,position=0):
 try:
  lines=(work/'local.m3u8').read_text(encoding='utf8').splitlines()
  seconds=0.;duration=None;all_segments=True;has_segment=False
  for line in lines:
   line=line.strip()
   if line.startswith('#EXTINF:'):
    duration=float(line.split(':',1)[1].split(',')[0])
   elif line and not line.startswith('#'):
    if duration is None or not re.fullmatch(r'\d{6}\.(?:m4s|ts)',line) or not (work/line).is_file():
     all_segments=False;break
    seconds+=duration;duration=None;has_segment=True
  return torrent_hls.reserva_suficiente(seconds,position,has_segment and all_segments and '#EXT-X-ENDLIST' in lines)
 except (OSError,ValueError):return False

def previews(items,player,retomar=True):
 result=[];states=estado()
 with closing(player.db()) as c:hist={x[0]:{'posicao':x[1],'duracao':x[2],'atualizado':x[3]} for x in c.execute('SELECT id,posicao,duracao,atualizado FROM historico')}
 for x in items:
  h=x.get('hash','')
  if not x.get('direto') or states.get(h,{}).get('state') not in ('downloading','pausedDL','hlsReady'):continue
  work=(ROOT/'player_cache'/'animefire'/h).resolve()
  if not (work/'local.m3u8').is_file():continue
  if (work/'init.mp4').is_file():first=work/'init.mp4'
  elif (work/'000000.ts').is_file():first=work/'000000.ts'
  else:continue
  vid=hashlib.sha256(('animefire\n'+h).encode()).hexdigest()
  historico_id=hashlib.sha256(('animefire\n'+x.get('history_hash',h)).encode()).hexdigest()
  if not reserva_local(work,(hist.get(historico_id) or {}).get('posicao',0) if retomar else 0):continue
  with player.LOCK:player.VIDEOS[vid]={'path':first,'base':work,'hash':h,'original':str(first),'direto':True}
  preview={'id':vid,'titulo':x['nome'],'pagina':x['pagina'],'fonte':x['fonte'],'imagem':x['imagem'],'episodio':x['episodio'],'arquivo':'Episódio em download.m3u8','hash':h,'historico':hist.get(vid),'direto':True,'streaming':True,'hls':True,'url':'/animefire/'+h+'/local.m3u8'}
  try:
   duration=float((work/'duration.txt').read_text(encoding='ascii'))
   if 0<duration<float('inf'):preview['duracao_total']=duration
  except (OSError,ValueError):pass
  result.append(preview)
 return result
