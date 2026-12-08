"""Sessões temporárias para assistir com limpeza segura e histórico persistente."""
import hashlib,json,os,re,secrets,shutil,sqlite3,threading,time,urllib.parse
from contextlib import closing
from pathlib import Path
import animefire_direto as anime
import filmes_manuais_drive
import player
import organizacao_torrent
import reserva_streaming
import torrent_hls
import minhaflix_torrserver as ts_stream
ROOT=Path(__file__).resolve().parent
CACHE=(ROOT/'player_cache'/'sessoes').resolve()
DB=ROOT/'assistir_temporario.sqlite3'
LOCK=threading.RLock()
CTX={}
CLEANING=set()
ETA_DIRETO={}
EXPIRAR=150

def configurar(**kwargs):
 global CACHE
 CTX.update(kwargs)
 CACHE=(Path(kwargs['videos']())/'CatalogoCacheTemporario').resolve()
def db():
 c=sqlite3.connect(DB,timeout=30)
 c.execute('CREATE TABLE IF NOT EXISTS sessoes(id TEXT PRIMARY KEY, dados TEXT NOT NULL, ultimo REAL NOT NULL, encerrando INTEGER NOT NULL DEFAULT 0)');return c

def gravar(s):
 with closing(db()) as c:c.execute('INSERT OR REPLACE INTO sessoes VALUES(?,?,?,?)',(s['id'],json.dumps(s,ensure_ascii=False),time.time(),int(s.get('encerrando',False))));c.commit()

def carregar(sid):
 if not isinstance(sid,str) or not re.fullmatch('[0-9a-f]{32}',sid):raise ValueError('Sessão inválida')
 with closing(db()) as c:r=c.execute('SELECT dados,encerrando FROM sessoes WHERE id=?',(sid,)).fetchone()
 if not r:raise ValueError('Sessão não encontrada ou já encerrada')
 s=json.loads(r[0]);s['encerrando']=bool(r[1]);return s

def pasta(sid):
 if not re.fullmatch('[0-9a-f]{32}',sid):raise ValueError('Sessão inválida')
 result=(CACHE/sid).resolve()
 if result.parent!=CACHE or result.name!=sid:raise ValueError('Pasta temporária inválida')
 return result

def qbit(path,data=None):
 with CTX['q_lock']:return CTX['api'](path,data)

def torrents():return json.loads(qbit('torrents/info'))

def com_hash(h):return next((t for t in torrents() if t.get('hash','').lower()==h),None)

def iniciar(item, experimental=False, episodio_alvo=None, retomar=True):
 if not item or item.get('animefire_titulo') or item.get('embedy_serie'):raise ValueError('Escolha um episódio ou uma fonte para assistir.')
 if episodio_alvo is not None and (not isinstance(episodio_alvo,list) or len(episodio_alvo)!=2 or any(type(n)!=int or not 1<=n<=999 for n in episodio_alvo)):raise ValueError('Episódio inválido.')
 original=item['hash']
 if not re.fullmatch('[0-9a-f]{40}',original or ''):raise ValueError('Esta fonte ainda não permite identificar o torrent para assistir em cache.')
 with LOCK:
  # qBittorrent identifies torrents globally. Do not attach two temporary viewers to one torrent.
  with closing(db()) as c:rows=c.execute('SELECT dados FROM sessoes').fetchall()
  if any(json.loads(r[0]).get('original')==original for r in rows):raise ValueError('Este título já está aberto em outra sessão temporária.')
  sid=secrets.token_hex(16);folder=pasta(sid);folder.mkdir(parents=True,exist_ok=False)
  s={'id':sid,'item':item,'original':original,'direto':bool(item.get('direto')),'proprio':False,'criado':time.time(),'experimental':bool(experimental),'episodio_alvo':episodio_alvo,'retomar':retomar}
  gravar(s)
  ts_stream.event(s, 'start', experimental=bool(experimental), direct_source=s['direto'], titulo=item.get('nome',''), episodio=item.get('episodio',''), fonte=item.get('fonte',''), provedor=item.get('provedor',''))
  try:
   if item.get('manual_drive') and experimental:
    s['engine']='manual_drive'
   elif s['direto']:
    existing=anime.estado().get(original)
    if existing and existing.get('state') in ('downloading','complete'):
     s['existente']=True
    else:
     s['proprio']=True;s['temp_hash']=hashlib.sha1(('sessao:'+sid).encode()).hexdigest()
     temp=dict(item,hash=s['temp_hash'],stream_experimental=bool(experimental));gravar(s)
     anime.iniciar(temp,str(folder))
   else:
    existing=com_hash(original)
    pacote=experimental and (organizacao_torrent.pacote(item) or episodio_alvo is not None)
    if pacote:
     if not ts_stream.begin(s,folder,CTX['corrigir'](item['link']),gravar):raise ValueError('A reprodução dos episódios deste pacote precisa do TorrServer ativo.')
    elif existing:
     s['existente']=True
     if experimental and existing.get('progress',0)<1 and not existing.get('seq_dl',False):
      s['restaurar_sequencial']=True;gravar(s)
      qbit('torrents/toggleSequentialDownload',{'hashes':original})
    elif ts_stream.begin(s,folder,CTX['corrigir'](item['link']),gravar):
     pass # Streaming via TorrServer; no qBittorrent download is created.
    else:
     s['proprio']=True;s['tag']='assistir_temp_'+sid;gravar(s)
     params={'urls':CTX['corrigir'](item['link']),'savepath':str(folder),'autoTMM':'false','tags':s['tag']}
     if experimental:params.update(sequentialDownload='true',firstLastPiecePrio='true')
     response=qbit('torrents/add',params)
     if response.strip()!='Ok.':
      try:result=json.loads(response)
      except (TypeError,ValueError):result={}
      if not isinstance(result,dict) or result.get('failure_count',0)!=0 or result.get('success_count',0)+result.get('pending_count',0)<1:
       raise RuntimeError('Não foi possível iniciar o torrent temporário.')
   gravar(s);return {'sessao':sid,'mensagem':'Preparando vídeo para assistir...'}
  except Exception:
   # Cleanup is restricted to the newly-created session and a verified temporary torrent.
   s['encerrando']=True;ETA_DIRETO.pop(sid,None);gravar(s);solicitar_limpeza(s);raise

def hist(vid):
 with closing(player.db()) as c:r=c.execute('SELECT posicao,duracao,atualizado FROM historico WHERE id=?',(vid,)).fetchone()
 return {'posicao':r[0],'duracao':r[1],'atualizado':r[2]} if r else None

def remap_direct(v,item):
 # Match the permanent episode identity, so history survives cache removal.
 old=v['id'];vid=hashlib.sha256(('animefire\n'+item['hash']).encode()).hexdigest()
 with player.LOCK:
  info=player.VIDEOS.get(old)
  if info:player.VIDEOS[vid]=dict(info,titulo=item['nome'],pagina=item['pagina'],fonte=item['fonte'],imagem=item['imagem'],episodio=item['episodio'],arquivo=v['arquivo'],history_hash=item['hash'])
 v.update({'id':vid,'historico':hist(vid),'temporario':True,'provedor':item.get('provedor','')});return v

def estimativa_direta(sid, progresso, estado):
 # Sem tamanho total no AnimeFire: estima a partir da evolução observada.
 agora=time.monotonic()
 with LOCK:
  amostras=ETA_DIRETO.setdefault(sid,[])
  if estado!='downloading' or progresso>=0.98:
   amostras.clear();return None
  amostras.append((agora,float(progresso)))
  while len(amostras)>1 and agora-amostras[0][0]>120:amostras.pop(0)
  if len(amostras)<2 or agora-amostras[0][0]<10:return None
  inicio,valor=amostras[0];delta=progresso-valor
  ultima_mudanca=amostras[0][0]
  for anterior,atual in zip(amostras,amostras[1:]):
   if atual[1]>anterior[1]:ultima_mudanca=atual[0]
  if delta<=0 or agora-ultima_mudanca>=30:return None
  return max(1,round((1-progresso)*(agora-inicio)/delta))

# MinhaFlix: modo de reproducao persistente v1
MODOS_SESSAO={}

def preparar_historico_modo(c):
 c.execute("CREATE TABLE IF NOT EXISTS historico_modo (id TEXT PRIMARY KEY, modo TEXT NOT NULL CHECK(modo IN ('streaming','assistir')))")

def registrar_modo(sid,vid):
 if not isinstance(sid,str) or not re.fullmatch('[0-9a-f]{32}',sid):return False
 if not isinstance(vid,str) or not re.fullmatch('[0-9a-f]{64}',vid):return False
 with LOCK:
  dados=MODOS_SESSAO.get(sid)
  if not dados or vid not in dados[1]:return False
  with closing(player.db()) as c:
   preparar_historico_modo(c)
   # Only persist a mode when playback progress has actually been saved.
   result=c.execute('INSERT OR REPLACE INTO historico_modo (id,modo) SELECT id,? FROM historico WHERE id=?',(dados[0],vid))
   c.commit()
   return result.rowcount>0

def manter(sid):
 if not isinstance(sid,str) or not re.fullmatch('[0-9a-f]{32}',sid):
  raise ValueError('Sessão inválida')
 with LOCK, closing(db()) as c, c:
  atualizado=c.execute('UPDATE sessoes SET ultimo=? WHERE id=? AND encerrando=0',(time.time(),sid))
  if not atualizado.rowcount:raise ValueError('Sessão não encontrada ou já encerrada')
 return {'estado':'ativa'}

def status(sid):
 result=_status_sem_modo(sid)
 if result.get('estado')=='pronto':
  with LOCK:
   try:s=carregar(sid)
   except ValueError:return result
   if not s.get('encerrando'):
    modo='streaming' if s.get('experimental') else 'assistir'
    ids={v['id'] for v in result.get('videos',[])+result.get('videos_disponiveis',[]) if isinstance(v.get('id'),str)}
    if not s.get('retomar',True):
     for v in result.get('videos',[])+result.get('videos_disponiveis',[]):v['historico']=None
    if ids:
     anterior=MODOS_SESSAO.get(sid)
     if anterior:ids.update(anterior[1])
     MODOS_SESSAO[sid]=(modo,ids)
 return result

def proximo(sid,direcao=1):
 with LOCK:
  s=carregar(sid)
  if s.get('encerrando') or s.get('engine')!='torrserver':raise ValueError('Próximo episódio indisponível nesta sessão.')
  s['retomar']=False
  ts_stream.proximo(s,gravar,direcao)
  return {'ok':True}

def _status_sem_modo(sid):
 with LOCK:
  s=carregar(sid)
  if s['encerrando']:raise ValueError('Sessão encerrada')
  gravar(s)
 item=s['item'];folder=pasta(sid)
 if s.get('engine')=='manual_drive':
  if not filmes_manuais_drive.buscar(item['id']):return {'estado':'erro','mensagem':'Filme removido do catálogo.'}
  v=filmes_manuais_drive.contexto_video(item)
  v.update(id=item['id'],historico=hist(item['id']),direto=True,temporario=True)
  return {'estado':'pronto','progresso':1,'videos':[v]}
 if s.get('engine')=='torrserver':return ts_stream.status(s)
 if s['direto']:
  if s.get('existente'):
   op=anime.biblioteca([item],CTX['videos'](),player)
   state=anime.estado().get(item['hash'],{})
  else:
   temp=dict(item,hash=s['temp_hash'])
   op=anime.biblioteca([temp],str(folder),player)
   state=anime.estado().get(s['temp_hash'],{})
  if state.get('state')=='error':return {'estado':'erro','mensagem':state.get('erro') or 'Falha no download.'}
  if state.get('state')=='complete' and not op:return {'estado':'erro','mensagem':'Arquivo concluído não encontrado.'}
  progresso=state.get('progress',0)
  if s.get('experimental') and not op:
   preview_item=dict(item if s.get('existente') else temp,history_hash=item['hash'])
   op=anime.previews([preview_item],player,s.get('retomar',True))
  eta=estimativa_direta(sid,progresso,state.get('state')) if not op else None
  mensagem=f'Preparando uma reserva de {reserva_streaming.ler()} segundos para o streaming.' if s.get('experimental') and not op else ''
  return {'estado':'pronto' if op else 'preparando','progresso':progresso,'mensagem':mensagem,'tempo_restante_segundos':eta,'videos':[remap_direct(v,item) for v in op]}
 t=com_hash(s['original'])
 if not t:return {'estado':'preparando','progresso':0,'videos':[]}
 if t.get('state','').lower() in ('error','missingfiles'):return {'estado':'erro','mensagem':'O torrent não pôde ser baixado.'}
 progresso=t.get('progress',0); estado_torrent=t.get('state','').lower(); fontes=t.get('num_seeds',0) or 0
 if s.get('experimental') and item.get('tipo')!='movie':
  files=json.loads(qbit('torrents/files?'+urllib.parse.urlencode({'hash':s['original']})))
  if sum(1 for f in files if Path(f.get('name','')).suffix.lower() in player.EXT)>1:
   return {'estado':'erro','mensagem':'A reprodução durante o download está indisponível para este pacote. Baixe no PC para organizar os episódios.'}
 if progresso>=1:
  def arquivos(h):return json.loads(qbit('torrents/files?'+urllib.parse.urlencode({'hash':h})))
  files=arquivos(s['original'])
  extrac=CTX['extrair_auto'](t,files)
  if extrac['estado']=='em_andamento':return {'estado':'preparando','progresso':1,'mensagem':'Download concluído. Extraindo arquivos compactados...','videos':[]}
  if extrac['estado']=='erro':return {'estado':'erro','mensagem':'Falha ao extrair: '+extrac['mensagem']}
  op=player.biblioteca([item],[t],lambda h:files)
  todos_videos=op[:]
  if s.get('episodio_alvo'):
   alvo=tuple(s['episodio_alvo'])
   op=[v for v in op if organizacao_torrent.episodio_arquivo(v.get('arquivo',''),item)==alvo]
   if not op:return {'estado':'erro','mensagem':'Episódio solicitado não identificado nos arquivos baixados.'}
  if not op:return {'estado':'erro','mensagem':'Não há vídeo compatível neste torrent.'}
  mensagem='Vídeo pronto.'
 else:
  op=[]
  if s.get('experimental'):
   op=CTX['streams'](t,item,True,s.get('retomar',True))
   if not op and torrent_hls.erro(s['original']):
    mensagem='Este formato não iniciou o streaming; aguardando o download completo.'
   else:mensagem=f'Preparando uma reserva de {reserva_streaming.ler()} segundos.'
  if 'meta' in estado_torrent:
   mensagem='Buscando informações do torrent; '+str(fontes)+' fonte(s) conectada(s).'
  elif not fontes and not t.get('num_leechs',0):
   mensagem='Aguardando conexão com fontes para baixar o vídeo.'
  elif not t.get('dlspeed',0):
   mensagem='Aguardando o envio das fontes conectadas.'
  else:
   velocidade=(t.get('dlspeed',0) or 0)/1048576
   mensagem='Baixando: %.1f MB/s · %d fonte(s) conectada(s). %s'%(velocidade,fontes,f'Preparando reserva de {reserva_streaming.ler()} segundos.' if s.get('experimental') else 'A reprodução começa após 100%.')

 eta=t.get('eta')
 if op or progresso>=1 or not t.get('dlspeed') or not isinstance(eta,(int,float)) or not 0<eta<8640000:eta=None
 for v in op:v['temporario']=True
 if op and s.get('experimental'):ts_stream.ready_once(s,mode='hls' if op[0].get('hls') else 'file')
 result={'estado':'pronto' if op else 'preparando','progresso':progresso,'mensagem':mensagem,'tempo_restante_segundos':eta,'videos':op,'engine':'qbittorrent'}
 if progresso>=1:
  for v in todos_videos:v['temporario']=True
  result['videos_disponiveis']=todos_videos
 return result

def liberar(sid,vid=None,posicao=None,duracao=None,*,expirada_antes=None):
 with LOCK:
  if expirada_antes is not None:
   with closing(db()) as c:
    if not c.execute('SELECT 1 FROM sessoes WHERE id=? AND encerrando=0 AND ultimo<?',
                     (sid,expirada_antes)).fetchone():return
  s=carregar(sid)
  if s['encerrando']:return
  # Store position before removing the registration/file.
  if vid and posicao is not None and duracao is not None:
   try:
    if s.get('engine')=='manual_drive' and vid==s['item']['id']:
     player.progresso(vid,posicao,duracao,contexto=filmes_manuais_drive.contexto_video(s['item']))
    elif not ts_stream.save_progress(vid,posicao,duracao):
     status(sid);player.progresso(vid,posicao,duracao)
    registrar_modo(sid,vid)
   except Exception:pass
  s['encerrando']=True;ETA_DIRETO.pop(sid,None);gravar(s)
 solicitar_limpeza(s)

def solicitar_limpeza(s):
 with LOCK:
  if s['id'] in CLEANING:return
  CLEANING.add(s['id'])
 threading.Thread(target=limpar,args=(s,),daemon=True).start()

def limpar(s):
 try:
  sid=s['id'];folder=pasta(sid)
  with LOCK:MODOS_SESSAO.pop(sid,None)
  if s.get('engine')=='torrserver':
   ts_stream.close_session(s)
   if folder.exists():shutil.rmtree(folder)
   with closing(db()) as c:c.execute('DELETE FROM sessoes WHERE id=?',(sid,));c.commit()
   return
  if not s.get('direto'):CTX['aguardar_extracao'](s['original'])
  if not s.get('direto'):CTX['stop_hls'](s['original'])
  if s.get('existente') and s.get('restaurar_sequencial'):
   t=com_hash(s['original'])
   if t and t.get('seq_dl',False):qbit('torrents/toggleSequentialDownload',{'hashes':s['original']})
  if s.get('proprio') and s.get('direto'):
   temp=dict(s['item'],hash=s['temp_hash'])
   with anime.LOCK:stop=anime.RUNNING.get(s['temp_hash'])
   if stop:stop.set()
   # In-flight requests can take up to 35 seconds. Never delete while a worker can still write.
   while True:
    with anime.LOCK:running=s['temp_hash'] in anime.RUNNING
    if not running:break
    time.sleep(.5)
   anime.controlar(temp,str(folder),'excluir')
  elif s.get('proprio'):
   t=com_hash(s['original'])
   if not t and time.time()-s.get('criado',0)<30:raise RuntimeError('Aguardando confirmação do torrent temporário antes da limpeza.')
   if t:
    tag=s.get('tag','');tags=[x.strip() for x in t.get('tags','').split(',')]
    save=Path(t.get('save_path','')).resolve()
    if not tag or tag not in tags or save!=folder:
     raise RuntimeError('Torrent temporário não possui marca e pasta esperadas; preservado.')
    qbit('torrents/delete',{'hashes':s['original'],'deleteFiles':'false'})
    for _ in range(30):
     if not com_hash(s['original']):break
     time.sleep(.2)
    if com_hash(s['original']):raise RuntimeError('Torrent temporário ainda está ativo; arquivos preservados.')
  if s.get('proprio'):
   with CTX['stream_lock']:
    for vid,info in list(CTX['stream_mapping'].items()):
     if Path(info.get('base','')).resolve()==folder:CTX['stream_mapping'].pop(vid,None)
   with player.LOCK:
    for vid,info in list(player.VIDEOS.items()):
     if (s.get('direto') and info.get('hash')==s.get('temp_hash')) or (not s.get('direto') and Path(info.get('base','')).resolve()==folder):player.VIDEOS.pop(vid,None)
  if folder.exists():shutil.rmtree(folder)
  if s.get('proprio') and not s.get('direto'):CTX['limpar_extracoes'](s['original'],folder)
  with closing(db()) as c:c.execute('DELETE FROM sessoes WHERE id=?',(sid,));c.commit()
 except Exception as e:
  print('Não foi possível limpar a sessão temporária:',type(e).__name__,str(e)[:250],flush=True)
 finally:
  with LOCK:CLEANING.discard(s['id'])

def autorizado_hash(h):
 with closing(db()) as c:rows=c.execute('SELECT dados FROM sessoes WHERE encerrando=0').fetchall()
 return any(json.loads(r[0]).get('temp_hash')==h for r in rows)

def rotina():
 # After restart there are no live player sessions: retry cleanup, never touch unowned files.
 with closing(db()) as c:rows=c.execute('SELECT dados FROM sessoes').fetchall()
 for (raw,) in rows:
  try:s=json.loads(raw);s['encerrando']=True;gravar(s);solicitar_limpeza(s)
  except Exception:pass
 while True:
  time.sleep(30)
  limite=time.time()-EXPIRAR
  with closing(db()) as c:
   rows=c.execute('SELECT id FROM sessoes WHERE encerrando=0 AND ultimo<?',(limite,)).fetchall()
   closing_rows=c.execute('SELECT dados FROM sessoes WHERE encerrando=1').fetchall()
  for (sid,) in rows:
   try:liberar(sid,expirada_antes=limite)
   except Exception:pass
  for (raw,) in closing_rows:
   try:solicitar_limpeza(json.loads(raw))
   except Exception:pass
