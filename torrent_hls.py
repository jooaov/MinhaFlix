"""Gera HLS a partir de trechos verificados de um torrent MKV."""
import json,math,os,re,shutil,subprocess,threading,time
from pathlib import Path
import torrent_stream
import reserva_streaming
LOCK=threading.RLock(); JOBS={}; CTX={}
RESERVA_SEGUNDOS=90

def playlist_inicio(data,inicio=0):
 try:segundos=float(inicio)
 except (TypeError,ValueError):segundos=0
 if not math.isfinite(segundos) or segundos<0:segundos=0
 lines=data.splitlines(keepends=True)
 if lines and lines[0].strip()==b'#EXTM3U':
  lines=[line for line in lines if not line.startswith(b'#EXT-X-START:')]
  offset=f'{segundos:.3f}'.rstrip('0').rstrip('.')
  lines.insert(1,f'#EXT-X-START:TIME-OFFSET={offset},PRECISE=YES\n'.encode('ascii'))
  return b''.join(lines)
 return data

def reserva_suficiente(segundos,position=0,completo=False):
 return segundos >= max(0,float(position or 0))+reserva_streaming.ler() or (completo and segundos>0)

def configurar(**kwargs):CTX.update(kwargs)
def base():return (Path(CTX['videos']())/'CatalogoCacheTemporario'/'hls').resolve()
def folder(vid):
 if not re.fullmatch('[0-9a-f]{64}',vid):raise ValueError('Vídeo inválido')
 root=base();p=(root/vid).resolve()
 if p.parent!=root or p.name.casefold()!=vid:raise ValueError('Pasta HLS inválida')
 return p

def carregar(path,info,pos,length):
 p=path
 if not p.exists() and str(p).endswith('.!qB'):p=Path(str(p)[:-4])
 if not p.exists() and not str(p).endswith('.!qB'):p=Path(str(p)+'.!qB')
 with p.open('rb') as f:f.seek(pos);return f.read(length)

def executar(job):
 vid=job['id'];info=job['info'];event=job['stop'];dest=folder(vid);proc=None;feeder=None
 try:
  dest.mkdir(parents=True,exist_ok=True)
  (dest/'owner.txt').write_text(job['hash'],encoding='ascii')
  initial=carregar(info['path'],info,0,min(8*1024*1024,info['ready']))
  probe=subprocess.run(['ffprobe','-v','error','-show_entries','stream=index,codec_type,codec_name:stream_tags=language:stream_disposition=default','-of','json','-i','pipe:0'],input=initial,capture_output=True,timeout=30,creationflags=0x08000000 if os.name=='nt' else 0)
  if event.is_set():return
  streams=json.loads(probe.stdout or b'{}').get('streams',[]);video=next((x for x in streams if x.get('codec_type')=='video'),None)
  audios=[x for x in streams if x.get('codec_type')=='audio'];legendado='legend' in info.get('idioma','').lower()
  portuguese=lambda x:(x.get('tags',{}).get('language','').lower() in ('por','pt','pt-br'))
  audio=next((x for x in audios if portuguese(x)!=legendado),None) or next((x for x in audios if x.get('disposition',{}).get('default')),None) or (audios[0] if audios else None)
  if not video:raise RuntimeError('Não foi possível identificar o vídeo MKV.')
  video_args=['-c:v','copy'] if video.get('codec_name')=='h264' else ['-c:v','libx264','-preset','veryfast','-crf','23','-pix_fmt','yuv420p']
  audio_args=['-c:a','copy'] if audio and audio.get('codec_name')=='aac' else ['-c:a','aac','-b:a','160k']
  maps=['-map','0:v:0']+(['-map','0:'+str(audio['index'])] if audio else [])
  cmd=['ffmpeg','-nostdin','-y','-hide_banner','-loglevel','error','-probesize','8000000','-i','pipe:0',*maps,'-sn',*video_args,*audio_args,'-f','hls','-hls_time','6','-hls_list_size','0','-hls_playlist_type','event','-hls_flags','temp_file+independent_segments','-hls_segment_filename',str(dest/'segment-%06d.ts'),str(dest/'playlist.m3u8')]
  proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x08000000 if os.name=='nt' else 0)
  with LOCK:job['proc']=proc
  def feed():
   pos=0;states=[];cached_index=-1
   try:
    while pos<info['size'] and not event.is_set():
     start_index=(info['offset']+pos)//info['piece'];end=min(info['size']-1,pos+1024*1024-1,(start_index+1)*info['piece']-info['offset']-1)
     if start_index!=cached_index or not torrent_stream.available(states,info['piece'],info['offset'],pos,end):
      states=CTX['states'](info['hash']);cached_index=start_index
     if not torrent_stream.available(states,info['piece'],info['offset'],pos,end):
      if event.wait(.5):break
      continue
     block=carregar(info['path'],info,pos,end-pos+1)
     if not block:
      if event.wait(.5):break
      continue
     proc.stdin.write(block);pos+=len(block)
   except (BrokenPipeError,ValueError,OSError):pass
   except Exception as exc:
    with LOCK:job['error']='Erro ao ler os dados do torrent: '+str(exc)[:200]
   finally:
    try:proc.stdin.close()
    except Exception:pass
  feeder=threading.Thread(target=feed,daemon=True);feeder.start()
  while proc.poll() is None:
   if event.wait(.2):proc.terminate();break
  if proc.poll() is None:proc.wait(timeout=10)
  feeder.join(timeout=10)
  if not event.is_set() and proc.returncode!=0:raise RuntimeError('Não foi possível preparar este MKV para reprodução.')
 except Exception as exc:
  if not event.is_set():
   with LOCK:job['error']=str(exc)[:300]
 finally:
  if proc and proc.poll() is None:
   try:proc.kill();proc.wait(timeout=5)
   except Exception:pass
  with LOCK:job['done']=True

def iniciar(vid,info):
 with LOCK:
  if vid in JOBS:return
  job={'id':vid,'hash':info['hash'],'info':info,'stop':threading.Event(),'proc':None,'done':False,'error':''};JOBS[vid]=job
  th=threading.Thread(target=executar,args=(job,),daemon=True);job['thread']=th;th.start()

def pronto(vid,position=0):
 with LOCK:job=JOBS.get(vid)
 if not job:return False
 p=folder(vid)/'playlist.m3u8'
 if not p.exists():return False
 try:
  lines=p.read_text(encoding='utf8').splitlines();seconds=sum(float(line.split(':',1)[1].split(',')[0]) for line in lines if line.startswith('#EXTINF:'))
  end='#EXT-X-ENDLIST' in lines
  return reserva_suficiente(seconds,position,end)
 except (OSError,ValueError):return False

def tem_trabalho(h):
 with LOCK:return any(j['hash']==h for j in JOBS.values())

def erro(h):
 with LOCK:return next((j['error'] for j in JOBS.values() if j['hash']==h and j['error']),'')

def servir(vid,name):
 if name!='playlist.m3u8' and not re.fullmatch(r'segment-\d{6}\.ts',name):return None
 with LOCK:
  if vid not in JOBS:return None
 p=folder(vid)/name
 return p if p.is_file() else None

def parar(h):
 with LOCK:jobs=[j for j in JOBS.values() if j['hash']==h]
 for j in jobs:
  j['stop'].set()
  with LOCK:proc=j.get('proc')
  if proc and proc.poll() is None:
   try:proc.terminate()
   except OSError:pass
  j['thread'].join(timeout=45)
  if j['thread'].is_alive():raise RuntimeError('Processamento do vídeo ainda está encerrando.')
  dest=folder(j['id'])
  if dest.exists():shutil.rmtree(dest)
  with LOCK:JOBS.pop(j['id'],None)
 # Recover caches left behind by a server restart, identified by the torrent hash.
 root=base()
 if root.is_dir():
  for entry in root.iterdir():
   if not re.fullmatch('[0-9a-f]{64}',entry.name) or not entry.is_dir():continue
   try:
    checked=folder(entry.name)
    marker=checked/'owner.txt'
    if checked==entry.resolve() and marker.is_file() and marker.read_text(encoding='ascii')==h:shutil.rmtree(checked)
   except (OSError,ValueError):pass
