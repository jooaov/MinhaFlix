"""Biblioteca e preparação dos vídeos dos torrents concluídos."""
import hashlib,json,math,os,re,shutil,sqlite3,subprocess,threading,time,tempfile
from pathlib import Path
from contextlib import closing
import extrair_arquivos
import organizacao_torrent
import catalogo_grupos
import tmdb_dados
ROOT=Path(__file__).resolve().parent
DB=ROOT/'historico_player.sqlite3'
CACHE=ROOT/'player_cache'
LOCK=threading.Lock()
VIDEOS={}
DIRECT={}
TAREFAS={}
EXT={'.mp4','.m4v','.mov','.mkv','.avi','.webm'}
FLAGS=0x08000000

def db():
    c=sqlite3.connect(DB,timeout=10)
    c.execute('CREATE TABLE IF NOT EXISTS historico(id TEXT PRIMARY KEY, posicao REAL NOT NULL, duracao REAL NOT NULL, atualizado REAL NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS historico_contexto(id TEXT PRIMARY KEY, titulo TEXT NOT NULL, pagina TEXT NOT NULL, fonte TEXT NOT NULL, imagem TEXT NOT NULL, episodio TEXT NOT NULL, arquivo TEXT NOT NULL, hash TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS convertidos(id TEXT PRIMARY KEY, hash TEXT NOT NULL, original TEXT NOT NULL, convertido TEXT NOT NULL)')
    return c

def limpar_cache_legado(alvo=None):
    """Remove apenas MP4s antigos do formato de cache descontinuado."""
    raiz=CACHE.resolve()
    if not raiz.is_dir():return 0
    candidatos=[Path(alvo)] if alvo is not None else raiz.glob('*.mp4')
    with closing(db()) as c:
        protegidos={Path(p).resolve() for row in c.execute('SELECT original,convertido FROM convertidos') for p in row if p}
    with LOCK:
        protegidos.update(Path(v['path']).resolve() for v in VIDEOS.values() if v.get('path'))
    minimo=time.time()-86400
    removidos=0
    for p in candidatos:
        try:
            if p.is_symlink() or not re.fullmatch(r'[0-9a-f]{64}\.mp4',p.name):continue
            p=p.resolve()
            if p.parent!=raiz or p in protegidos or not p.is_file() or p.stat().st_mtime>=minimo:continue
            p.unlink()
            removidos+=1
        except OSError:
            continue
    return removidos

def biblioteca(itens, torrents, arquivos):
    por_hash={}
    for x in itens:
        if x.get('hash') and x['hash'] not in por_hash:por_hash[x['hash']]=x
    lista=[];registro={}
    with closing(db()) as conn: convertidos=conn.execute('SELECT id,hash,original,convertido FROM convertidos').fetchall()
    for torrent in torrents:
        h=torrent.get('hash','').lower();item=por_hash.get(h)
        if not item:continue
        base=Path(torrent['save_path']).resolve()
        try:files=arquivos(h) if torrent.get('progress',0)>=1 else []
        except Exception:continue
        paths=[]
        for f in files:
            if f.get('progress',0)<1:continue
            try:
                parts=extrair_arquivos.caminho_seguro(f['name']).parts
                path=base.joinpath(*parts).resolve()
                if not path.is_relative_to(base) or not path.is_file():continue
                if path.suffix.lower() in EXT:paths.append(path)
                elif extrair_arquivos.suportado(path):
                    folder=path.parent/path.stem
                    if folder.is_dir() and folder.resolve().is_relative_to(base):
                        for found in folder.rglob('*'):
                            if found.is_file() and found.suffix.lower() in EXT:
                                real=found.resolve()
                                if real.is_relative_to(folder.resolve()) and real.is_relative_to(base):paths.append(real)
            except (OSError,ValueError,KeyError):continue
        mapped={Path(q[3]).resolve() for q in convertidos if q[1]==h}
        paths=[p for p in paths if p not in mapped]
        for vid,hh,original,converted in convertidos:
            if hh != h:continue
            original_path=Path(original).resolve();converted_path=Path(converted).resolve()
            if original_path.is_relative_to(base) and converted_path.is_relative_to(base) and converted_path.is_file():paths.append(original_path)
        paths=sorted(set(paths),key=lambda p:str(p).casefold())
        tipo=item.get('tipo') or tmdb_dados.resumo(item.get('pagina','')).get('tipo') or catalogo_grupos.tipo(item)
        if tipo=='movie' and paths:
            paths=[max(paths,key=lambda p:p.stat().st_size if p.is_file() else 0)]
        for p in paths:
            rel=str(p.relative_to(base));vid=hashlib.sha256((h+'\n'+rel).encode()).hexdigest()
            convertido=next((Path(q[3]).resolve() for q in convertidos if q[0]==vid and q[1]==h),None)
            if convertido and convertido.is_file() and convertido.is_relative_to(base):p=convertido
            if not p.is_file():continue
            ep=organizacao_torrent.episodio_arquivo(rel,item) if tipo!='movie' else None
            rotulo=f'S{ep[0]:02d}E{ep[1]:02d}' if ep else item.get('episodio','')
            registro[vid]={'path':p,'base':base,'hash':h,'original':str(base / rel),'titulo':item['nome'],'pagina':item['pagina'],'fonte':item['fonte'],'imagem':item['imagem'],'episodio':rotulo,'arquivo':p.name}
            lista.append({'id':vid,'titulo':item['nome'],'pagina':item['pagina'],'fonte':item['fonte'],'imagem':item['imagem'],'episodio':rotulo,'arquivo':p.name,'hash':h})
    with LOCK:
        VIDEOS.clear();VIDEOS.update(registro)
    with closing(db()) as c:hist={x[0]:{'posicao':x[1],'duracao':x[2],'atualizado':x[3]} for x in c.execute('SELECT id,posicao,duracao,atualizado FROM historico')}
    for x in lista:x['historico']=hist.get(x['id'])
    with closing(db()) as c:
        for x in lista:
            if x['historico']:
                c.execute('INSERT OR IGNORE INTO historico_contexto VALUES (?,?,?,?,?,?,?,?)',(x['id'],x['titulo'],x['pagina'],x['fonte'],x['imagem'],x.get('episodio',''),x['arquivo'],x['hash']))
        c.commit()
    return lista

def video(vid):
    if not isinstance(vid,str) or not re.fullmatch('[0-9a-f]{64}',vid):raise ValueError('Vídeo inválido')
    with LOCK: info=VIDEOS.get(vid)
    if not info:raise ValueError('Vídeo não está na biblioteca; atualize a página.')
    path=info['path'].resolve()
    if not path.is_relative_to(info['base']) or not path.is_file():raise ValueError('Arquivo de vídeo não encontrado.')
    return path

def pronto(vid):
    return video(vid)

def metadados(path):
    exe=shutil.which('ffprobe')
    if not exe:raise RuntimeError('ffprobe não encontrado')
    r=subprocess.run([exe,'-v','error','-show_entries','format=duration:stream=codec_type,codec_name','-of','json',str(path)],capture_output=True,timeout=60,creationflags=FLAGS,check=True)
    return json.loads(r.stdout)

def converter(vid,path,info):
    temp=None
    try:
        ffmpeg=shutil.which('ffmpeg')
        if not ffmpeg:raise RuntimeError('FFmpeg não encontrado')
        source_stat=path.stat();original_meta=metadados(path)
        original_duration=float(original_meta.get('format',{}).get('duration',0))
        if original_duration<=0:raise ValueError('Não foi possível verificar a duração do original')
        destino=path.with_suffix('.mp4')
        if destino != path and destino.exists():raise ValueError('Já existe um MP4 com esse nome; nenhum arquivo foi alterado.')
        fd,name=tempfile.mkstemp(prefix='.convertendo_',suffix='.mp4',dir=path.parent);os.close(fd);temp=Path(name)
        result=subprocess.run([ffmpeg,'-nostdin','-y','-v','error','-i',str(path),'-map','0:v:0','-map','0:a?','-c:v','libx264','-preset','veryfast','-crf','23','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-movflags','+faststart',str(temp)],capture_output=True,creationflags=FLAGS)
        if result.returncode:raise RuntimeError('Falha na conversão: '+result.stderr.decode('utf8','replace')[-500:])
        meta=metadados(temp);duracao=float(meta.get('format',{}).get('duration',0));streams=meta.get('streams',[])
        original_audio=sum(1 for x in original_meta.get('streams',[]) if x.get('codec_type')=='audio')
        if not any(x.get('codec_type')=='video' and x.get('codec_name')=='h264' for x in streams) or sum(1 for x in streams if x.get('codec_type')=='audio') != original_audio or abs(duracao-original_duration)>max(3,original_duration*.02):raise RuntimeError('O MP4 não passou na verificação de duração e faixas.')
        verify=subprocess.run([ffmpeg,'-nostdin','-v','error','-xerror','-i',str(temp),'-map','0:v:0','-map','0:a?','-f','null','-'],capture_output=True,creationflags=FLAGS)
        if verify.returncode:raise RuntimeError('O MP4 não passou na verificação de reprodução.')
        current=path.stat()
        if (current.st_size,current.st_mtime_ns)!=(source_stat.st_size,source_stat.st_mtime_ns):raise RuntimeError('O original mudou durante a conversão; ele foi preservado.')
        if destino==path:
            os.replace(temp,path);temp=None
        else:
            # O link é atômico e falha se outro arquivo já existir no destino.
            os.link(temp,destino);temp.unlink();temp=None
        with closing(db()) as c:
            c.execute('INSERT OR REPLACE INTO convertidos VALUES (?,?,?,?)',(vid,info['hash'],info['original'],str(destino)));c.commit()
        with LOCK:
            if vid in VIDEOS:VIDEOS[vid]['path']=destino
        if destino!=path:path.unlink()
        with LOCK:TAREFAS[vid]={'estado':'pronto','mensagem':'Conversão concluída. O arquivo original foi substituído pelo MP4.'}
    except Exception as exc:
        with LOCK:TAREFAS[vid]={'estado':'erro','mensagem':str(exc)+' O original foi mantido quando possível.'}
        if temp:
            try:temp.unlink(missing_ok=True)
            except OSError:pass

def iniciar_conversao(vid):
    path=video(vid)
    with LOCK:
        status=TAREFAS.get(vid)
        if status and status['estado']=='convertendo':raise ValueError('Conversão já está em andamento')
        info=VIDEOS[vid].copy()
        TAREFAS[vid]={'estado':'convertendo'}
    threading.Thread(target=converter,args=(vid,path,info),daemon=True).start()
    return {'estado':'convertendo'}

def status_conversao(vid):
    with LOCK:return TAREFAS.get(vid,{'estado':'inexistente'}).copy()

def progresso(vid,posicao,duracao,*,contexto=None):
    if contexto is None:
        video(vid)
        with LOCK:contexto=VIDEOS.get(vid,{}).copy()
    p=float(posicao);d=float(duracao)
    if not math.isfinite(p) or not math.isfinite(d) or p<0 or d<0 or p>7*86400 or d>7*86400:raise ValueError('Posição inválida')
    if d and p>d+5:raise ValueError('Posição inválida')
    with closing(db()) as c:
        c.execute('INSERT OR REPLACE INTO historico VALUES (?,?,?,?)',(vid,p,d,time.time()))
        info=contexto
        if info.get('pagina'):
            c.execute('INSERT OR REPLACE INTO historico_contexto VALUES (?,?,?,?,?,?,?,?)',(vid,info.get('titulo',''),info['pagina'],info.get('fonte',''),info.get('imagem',''),info.get('episodio',''),info.get('arquivo',''),info.get('history_hash') or info.get('hash','')))
        c.commit()
