import shutil, time
import base64, ctypes, getpass, hashlib, http.cookiejar, json, os, re, secrets, sqlite3, threading, urllib.parse, urllib.request, urllib.error, mimetypes
from ctypes import wintypes
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import atualizar_novidades
import coletar_baixetorrent
import coletar_animestorrents
import coletar_torrentfilmeshd
import coletar_apachetorrents
import coletar_filmeflix
import coletar_redecanais
import redecanais_metadados
import redecanais_direto
import coletar_embedyplayer
import importacoes
import filmes_manuais_drive
import validar_redecanais
import abyss_duplicatas
import atualizar_animefire
import extrair_arquivos
import extracao_automatica
import player
import torrent_stream
import torrent_seeds
import torrent_formatos
import torrent_hls
import minhaflix_torrserver as ts_stream
import revisar_versoes
import tmdb_dados
import imdb_dados
import assistir_temporario
import animefire_direto
import subdl_legendas
import catalogo_grupos
import sagas_catalogo
import favoritos
import deduplicar
import energia_pc
import revisar_seeds
import streaming_catalogo
import organizacao_torrent
import reserva_streaming

PASTA = Path(__file__).resolve().parent
DB = PASTA / 'progresso_torrents.sqlite3'
QBIT = 'http://127.0.0.1:8080'
TOKEN = os.environ.get('CATALOGO_TOKEN') or secrets.token_urlsafe(24)
DESLIGAMENTO_PC = energia_pc.Desligamento()
LOCK = threading.Lock()
VERIFICAR_NOVIDADES = threading.Event()
VERIFICAR_BAIXE = threading.Event()
VERIFICAR_ANIME = threading.Event()
VERIFICAR_TORRENTHD = threading.Event()
VERIFICAR_APACHE = threading.Event()
VERIFICAR_FILMEFLIX = threading.Event()
VERIFICAR_ANIMEFIRE = threading.Event()
VERIFICAR_REDECANAIS = threading.Event()
VERIFICAR_EMBEDY = threading.Event()
ENCERRAR_NOVIDADES = threading.Event()
ESTADO_ATUALIZACAO = {'planeta': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'baixe': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'anime': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'torrenthd': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'filmeflix': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'animefire': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}}
ESTADO_ATUALIZACAO_LOCK = threading.Lock()
ESTADO_ATUALIZACAO['apache'] = {'estado':'aguardando_importacao','mensagem':'Aguardando conclusão da importação inicial'}
ESTADO_ATUALIZACAO['redecanais'] = {'estado':'aguardando','mensagem':'Aguardando importacao'}

def rotina_atualizacao(nome, trigger, stop, verificar, pronto):
    while importacoes.aguardar(nome,stop):
        trigger.clear()
        try:
            with sqlite3.connect(DB, timeout=15) as db:
                liberado = pronto(db)
            if not liberado:
                with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO[nome] = {'estado':'aguardando_importacao', 'mensagem':'Aguardando conclusão da importação inicial'}
                trigger.wait(60)
                continue
            with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO[nome] = {'estado':'verificando', 'mensagem':'Verificando novidades'}
            if not verificar():
                with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO[nome] = {'estado':'aguardando_importacao', 'mensagem':'Aguardando conclusão da importação inicial'}
                trigger.wait(60)
                continue
            with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO[nome] = {'estado':'concluido', 'mensagem':'Verificação concluída'}
        except Exception as exc:
            with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO[nome] = {'estado':'erro', 'mensagem':str(exc)[:300]}
        trigger.wait(3600)

def rotina_animefire():
    while importacoes.aguardar("animefire",ENCERRAR_NOVIDADES):
        VERIFICAR_ANIMEFIRE.clear()
        try:
            with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO['animefire'] = {'estado':'verificando','mensagem':'Verificando lançamentos'}
            resultado=atualizar_animefire.verificar(ENCERRAR_NOVIDADES)
            estado='erro' if resultado['falhas'] else 'concluido'
            with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO['animefire'] = {'estado':estado,'mensagem':resultado['mensagem']}
        except Exception as exc:
            try:atualizar_animefire.log('Erro na verificação: '+str(exc)[:250])
            except OSError:pass
            with ESTADO_ATUALIZACAO_LOCK: ESTADO_ATUALIZACAO['animefire'] = {'estado':'erro','mensagem':str(exc)[:300]}
        VERIFICAR_ANIMEFIRE.wait(3600)

EXTRACOES = {}
EXTRACOES_LOCK = threading.Lock()
COOKIE = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(COOKIE))

class Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_byte))]

def dpapi(data, protect):
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    dest = Blob()
    if protect:
        ok = ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest))
    else:
        ok = ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest))
    if not ok: raise ctypes.WinError()
    try: return ctypes.string_at(dest.pbData, dest.cbData)
    finally: ctypes.windll.kernel32.LocalFree(dest.pbData)

def videos():
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders') as k:
        return winreg.QueryValueEx(k, 'My Video')[0]

def api(path, data=None):
    raw = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(QBIT + '/api/v2/' + path, data=raw, headers={'Origin': QBIT, 'Referer': QBIT + '/'})
    try:
        with OPENER.open(req, timeout=10) as r: return r.read().decode('utf-8')
    except urllib.error.HTTPError as exc:
        if exc.code != 403 or path == 'auth/login': raise
        cred = PASTA / 'credenciais.dat'
        if not cred.exists(): raise
        user, password = json.loads(dpapi(cred.read_bytes(), False).decode('utf-8'))
        login = api('auth/login', {'username':user,'password':password}).strip()
        if login not in ('', 'Ok.'): raise RuntimeError('Não foi possível renovar a sessão do qBittorrent')
        with OPENER.open(req, timeout=10) as r: return r.read().decode('utf-8')

def corrigir_magnet(link):
    if not link.lower().startswith('magnet:?'): return link
    parts = urllib.parse.urlsplit(link)
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    fixed = []
    for key, value in pairs:
        if key.lower()=='xt':
            nested=re.fullmatch(r'(?i)u?magnet:\?xt=(urn:?btih:?(?:[0-9a-f]{40}|[a-z2-7]{32}))',value)
            if nested:value=nested.group(1)
            m=re.fullmatch(r'(?i)urn:?btih:?([0-9a-f]{40}|[a-z2-7]{32})',value)
            if m:value='urn:btih:'+m.group(1)
        if key == 'tr' and not urllib.parse.urlsplit(value).scheme:
            m = re.fullmatch(r'(udp|https?)([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})([0-9]{1,5})(announce)?', value)
            if m:
                scheme, host, port, path = m.groups()
                value = f'{scheme}://{host}:{port}' + ('/announce' if path else '')
        fixed.append((key, value))
    return 'magnet:?' + urllib.parse.urlencode(fixed)

def episodio(rotulo, versao):
    m = re.search(r'(?i)S\d{1,2}E(\d{1,3})(?:-(?:E)?(\d{1,3})(?!\d))?', versao or '')
    if m:
        return 'Episódios ' + m.group(1) + '–' + m.group(2) if m.group(2) else 'Episódio ' + m.group(1)
    m = re.search(r'(?i)epis[oó]dios?\s*\d+(?:\s*[-–a]\s*\d+)?(?:\s+final)?', rotulo or '')
    if m:return m.group(0)
    m = re.search(r'(?i)\bep\.?\s*(\d{1,3})(?:\s*[-–]\s*(?:ep\.?\s*)?(\d{1,3}))?', rotulo or '')
    if m:return 'Episódios '+m.group(1)+'–'+m.group(2) if m.group(2) else 'Episódio '+m.group(1)
    return ''

def formatos_video(*textos):
    formatos=set()
    for texto in textos:
        if not isinstance(texto,str):continue
        for match in re.finditer(r'(?i)(?<![a-z0-9])(mkv|mp4|m4v|mov|avi|webm)(?![a-z0-9])',texto):
            formatos.add(match.group(1).upper())
    return ' / '.join(sorted(formatos))

def validar_fonte_torrent(item):
    if not item or item.get('direto'):return
    if item.get('link','').lower().startswith('magnet:') and not item.get('hash'):
        raise ValueError('O link magnético desta fonte está corrompido. Escolha outra fonte.')
    if item.get('torrent_v2'):
        with LOCK:info=json.loads(api('app/buildInfo'))
        versao=str(info.get('libtorrent',''))
        if versao.startswith('1.'):
            raise ValueError('Esta fonte usa torrent v2; o qBittorrent instalado usa libtorrent 1 e não suporta este formato. Escolha outra fonte ou instale uma versão com libtorrent 2.')

STREAMS = {}
STREAMS_LOCK = threading.Lock()

def preparar_streams(torrent, item, permitir_mkv=False, retomar=True):
    h=torrent.get('hash','').lower()
    if not re.fullmatch('[0-9a-f]{40}',h):return []
    if torrent.get('progress',0)>=1 and not permitir_mkv:return []
    if torrent.get('progress',0)<1 and not torrent.get('seq_dl',False):return []
    query=urllib.parse.urlencode({'hash':h})
    with LOCK:
        files=json.loads(api('torrents/files?'+query))
        props=json.loads(api('torrents/properties?'+query))
        states=json.loads(api('torrents/pieceStates?'+query))
    maiores=[f for f in files if Path(f.get('name','')).suffix.lower() in player.EXT and f.get('priority',0)]
    principal=max(maiores,key=lambda f:f.get('size',0),default=None) if item.get('tipo')=='movie' else None
    piece=props.get('piece_size',0)
    if not isinstance(files,list) or not isinstance(states,list) or not isinstance(piece,int) or piece<=0:return []
    offset=0;result=[]
    mkvs=sum(1 for f in files if str(f.get('name','')).lower().endswith('.mkv') and f.get('priority',0))
    for n,f in enumerate(files):
        size=f.get('size',0); current=offset;offset+=size
        if principal is not None and f is not principal:continue
        if not isinstance(size,int) or size<=0 or not f.get('priority',0):continue
        try:
            name=f['name']; rel=extrair_arquivos.caminho_seguro(name);base=Path(torrent['save_path']).resolve();path=(base/rel).resolve()
            extensao=path.suffix.lower()
            if not path.is_relative_to(base) or extensao not in (('.mp4','.m4v','.mov','.mkv') if permitir_mkv else ('.mp4','.m4v','.mov')):continue
            if extensao=='.mkv' and mkvs!=1:continue
            if extensao!='.mkv' and torrent.get('progress',0)>=1:continue
            if not path.is_file():
                temp=Path(str(path)+'.!qB')
                if temp.is_file():path=temp
                else:continue
            piece_range=f.get('piece_range')
            if not piece_range or piece_range[0]!=current//piece:continue
            ready=torrent_stream.contiguous(states,piece,current,size)
            needed=min(size,(16 if extensao=='.mkv' else 4)*1024*1024)
            if ready<needed:continue
            if extensao!='.mkv' and not torrent_stream.mp4_faststart(path,min(ready,16*1024*1024)):continue
            vid=hashlib.sha256((h+'\n'+str(rel)).encode()).hexdigest()
            info={'hash':h,'offset':current,'size':size,'piece':piece,'path':path,'base':base,'original':str(base/rel)}
            if extensao!='.mkv':
                with STREAMS_LOCK:STREAMS[vid]=info
            with player.LOCK:player.VIDEOS[vid]={'hash':h,'path':path,'base':base,'original':str(base/rel),'titulo':item['nome'],'pagina':item['pagina'],'fonte':item['fonte'],'imagem':item['imagem'],'episodio':episodio(name,item.get('versao','')),'arquivo':Path(name).name}
            with closing(player.db()) as conn:
                row=conn.execute('SELECT posicao,duracao,atualizado FROM historico WHERE id=?',(vid,)).fetchone()
            hist={'posicao':row[0],'duracao':row[1],'atualizado':row[2]} if row else None
            if permitir_mkv:
                info['ready']=ready;info['idioma']=item.get('idioma','')
                torrent_hls.iniciar(vid,info)
                if not torrent_hls.pronto(vid,(hist or {}).get('posicao',0) if retomar else 0):continue
                result.append({'id':vid,'titulo':item['nome'],'pagina':item['pagina'],'fonte':item['fonte'],'imagem':item['imagem'],'episodio':episodio(name,item.get('versao','')),'arquivo':Path(name).name,'hash':h,'historico':hist,'streaming':True,'hls':True,'url':'/torrent-hls/'+vid+'/playlist.m3u8'})
                continue
            result.append({'id':vid,'titulo':item['nome'],'pagina':item['pagina'],'fonte':item['fonte'],'imagem':item['imagem'],'episodio':episodio(name,item.get('versao','')),'arquivo':Path(name).name,'hash':h,'historico':hist,'streaming':True})
        except (ValueError,OSError,KeyError,TypeError):continue
    return result

def arquivos_torrent(hash_):
    if not isinstance(hash_,str) or not re.fullmatch('[0-9a-f]{40}',hash_): raise ValueError('Torrent inválido')
    if not any(x['hash']==hash_ for x in itens()): raise ValueError('Torrent não pertence ao catálogo')
    with LOCK:
        todos=json.loads(api('torrents/info'))
        torrent=next((x for x in todos if x['hash'].lower()==hash_),None)
        if not torrent: raise ValueError('Torrent não está no qBittorrent')
        if torrent['progress'] < 1: raise ValueError('A lista está disponível após o download completo.')
        lista=json.loads(api('torrents/files?'+urllib.parse.urlencode({'hash':hash_})))
    return torrent, lista

def arquivo_torrent(torrent, arquivos, indice):
    if isinstance(indice,bool) or not isinstance(indice,int): raise ValueError('Arquivo inválido')
    item=next((f for n,f in enumerate(arquivos) if f.get('index',n)==indice),None)
    if not item or item.get('progress',0)<1: raise ValueError('Arquivo não está concluído')
    nome=item.get('name',''); caminho_seguro=extrair_arquivos.caminho_seguro(nome)
    base=Path(torrent['save_path']).resolve(); caminho=(base.joinpath(*caminho_seguro.parts)).resolve()
    if not caminho.is_relative_to(base) or not caminho.is_file():raise ValueError('Arquivo não encontrado na pasta do torrent')
    if not extrair_arquivos.suportado(caminho):raise ValueError('Formato não suportado; use ZIP ou RAR.')
    return caminho

def extrair_tarefa(chave,caminho):
    try:
        destino=extrair_arquivos.extrair(caminho);resultado={'estado':'concluido','mensagem':'Extraído em: '+destino}
    except Exception as exc: resultado={'estado':'erro','mensagem':str(exc)}
    with EXTRACOES_LOCK: EXTRACOES[chave]=resultado

CATALOGO_CACHE_LOCK = threading.RLock()
CATALOGO_CACHE = {'ate': 0, 'itens': None, 'grupos': None, 'revisao': None}

def revisao_fontes():
    revisao=[]
    bancos=(DB,animefire_direto.catalogo.DB,coletar_filmeflix.DB,filmes_manuais_drive.DB)
    for banco in bancos:
        for caminho in (banco,banco.with_name(banco.name+'-wal')):
            try:
                info=caminho.stat()
                revisao.append((info.st_mtime_ns,info.st_size))
            except FileNotFoundError:
                revisao.append(None)
    return (*revisao,animefire_direto.embedy_direto.revisao())

def itens():
    with CATALOGO_CACHE_LOCK:
        revisao=revisao_fontes()
        if (CATALOGO_CACHE['itens'] is not None and CATALOGO_CACHE['revisao']==revisao
                and time.monotonic() < CATALOGO_CACHE['ate']):
            return CATALOGO_CACHE['itens']
        result = carregar_itens()
        grupos = catalogo_grupos.agrupar(result)
        for grupo in grupos[0]:
            is_anime = grupo_e_anime(grupo)
            for item in grupo: item['anime'] = is_anime
        CATALOGO_CACHE.update(ate=time.monotonic()+30, itens=result, grupos=grupos,revisao=revisao)
        return result

# RedeCanais: catalogue metadata only; playback functions keep using itens().
CATALOGO_RC_CACHE = {'base':None,'itens':None,'grupos':None,'ate':0,'liberadas':None}

def itens_catalogo(base=None):
    base = itens() if base is None else base
    with CATALOGO_CACHE_LOCK:
        try:
            liberadas = redecanais_direto.paginas_reproduziveis()
            if (CATALOGO_RC_CACHE['base'] is base and CATALOGO_RC_CACHE['liberadas']==liberadas
                    and time.monotonic()<CATALOGO_RC_CACHE['ate']):
                return CATALOGO_RC_CACHE['itens']
            extras = redecanais_metadados.listar(paginas=liberadas)
        except (OSError,sqlite3.Error) as exc:
            print('RedeCanais metadata: '+str(exc)[:200],flush=True)
            liberadas,extras = None,[]
        extras = redecanais_metadados.enriquecer(extras,tmdb_dados,imdb_dados)
        groups,_=grupos_catalogo(base)
        result=base+extras
        with tmdb_dados.LOCK: rc_cache_tmdb=tmdb_dados.CACHE.copy()
        agrupados=redecanais_metadados.agrupar(groups,extras,catalogo_grupos,rc_cache_tmdb)
        for group in agrupados[0]:
            for x in group:
                if x.get('redecanais_metadados'):x['anime']=grupo_e_anime(group)
        CATALOGO_RC_CACHE.update(base=base,itens=result,grupos=agrupados,ate=time.monotonic()+30,liberadas=liberadas)
        return result

def grupos_catalogo(entries):
    with CATALOGO_CACHE_LOCK:
        if entries is CATALOGO_RC_CACHE['itens'] and CATALOGO_RC_CACHE['grupos'] is not None:
            return CATALOGO_RC_CACHE['grupos']
        if entries is CATALOGO_CACHE['itens']:
            return CATALOGO_CACHE['grupos']
    return catalogo_grupos.agrupar(entries)

def carregar_itens():
    if not DB.exists(): return []
    with closing(sqlite3.connect(f'file:{DB.as_posix()}?mode=ro', uri=True)) as db:
        has_details = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='detalhes'").fetchone()
        sql = "SELECT l.pagina, l.link, COALESCE(d.titulo,''), COALESCE(d.imagem,'') FROM links l LEFT JOIN detalhes d ON d.pagina=l.pagina ORDER BY l.pagina" if has_details else "SELECT pagina, link, '', '' FROM links ORDER BY pagina"
        has_options = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='opcoes'").fetchone()
        if has_options:
            sql = "SELECT o.pagina, o.link, COALESCE(d.titulo,''), COALESCE(d.imagem,''), o.grupo, o.qualidade, o.formato, o.tamanho, o.indice FROM opcoes o LEFT JOIN detalhes d ON d.pagina=o.pagina UNION ALL SELECT l.pagina, l.link, COALESCE(d.titulo,''), COALESCE(d.imagem,''), '', '', '', '', '' FROM links l LEFT JOIN detalhes d ON d.pagina=l.pagina WHERE NOT EXISTS (SELECT 1 FROM opcoes o WHERE o.pagina=l.pagina AND o.link=l.link) ORDER BY 1"
        else:
            sql = "SELECT pagina, link, '', '', '', '', '', '', '' FROM links ORDER BY pagina"
        rows = db.execute(sql).fetchall()
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seeds_removidos'").fetchone():
            removidos=set(db.execute('SELECT pagina,link FROM seeds_removidos'))
            rows=[row for row in rows if (row[0],row[1]) not in removidos]
    result = []
    for page, link, titulo, imagem, grupo, qualidade, formato, tamanho, indice in rows:
        u = urllib.parse.urlparse(corrigir_magnet(link)); q = urllib.parse.parse_qs(u.query)
        name = titulo or q.get('dn', [''])[0] or urllib.parse.unquote(urllib.parse.urlparse(page).path.strip('/').replace('-', ' ')).title()
        hash_ = '';torrent_v2=False
        for xt in q.get('xt', []):
            match=re.fullmatch(r'(?i)urn:btih:([0-9a-f]{40}|[a-z2-7]{32})',xt)
            if match:
                hash_ = match.group(1).lower()
                if len(hash_) == 32:
                    try: hash_ = base64.b32decode(hash_.upper()).hex()
                    except ValueError: hash_ = ''
                break
        if not hash_:
            for xt in q.get('xt', []):
                match=re.fullmatch(r'(?i)urn:btmh:1220([0-9a-f]{64})',xt)
                if match:hash_=match.group(1)[:40].lower();torrent_v2=True;break
        result.append({'id':hashlib.sha256((page+'\n'+link+'\n'+grupo+'\n'+indice).encode()).hexdigest(), 'nome':name, 'idioma':{'dual_audio':'Dual áudio','dublado':'Dublado','legendado':'Legendado','nacional':'Nacional'}.get(grupo, grupo.replace('_',' ').title()), 'qualidade':qualidade, 'formato':formato, 'episodio':episodio(formato, q.get('dn',[''])[0]), 'tamanho':tamanho, 'pagina':page, 'fonte':({'www.baixetorrent.org':'BaixeTorrent','www.animestorrents.com':'AnimesTorrents','www.torrentfilmeshd1.org':'Torrent Filmes HD','apachetorrents.com':'ApacheTorrents'}.get(urllib.parse.urlparse(page).hostname,'Planeta Filmes')), 'imagem':imagem, 'versao':q.get('dn', [''])[0], 'hash':hash_, 'torrent_v2':torrent_v2, 'link':link})
    result.extend(animefire_direto.listar())
    result.extend(filmes_manuais_drive.itens())
    result=imdb_dados.aplicar(tmdb_dados.enriquecer(result))
    for item in result:
        if item.get('embedy_url') or item.get('embedy_serie'):
            caminho=item.get('embedy_url') or item['pagina']
            partes=urllib.parse.urlsplit(caminho).path.split('/')
            serie=item.get('embedy_serie') or len(partes)==5
            item['tipo']='tv' if serie else 'movie'
            ident=partes[-3] if serie else partes[-1]
            if ident.startswith('tt'):item['imdb_id']=ident
    try:
        with LOCK:ativos=json.loads(api('torrents/info'))
        aliases={}
        for torrent in ativos:
            atual=torrent.get('hash','').lower()
            if not re.fullmatch(r'[0-9a-f]{40}',atual):continue
            for anterior in (torrent.get('infohash_v1',''),(torrent.get('infohash_v2','') or '')[:40]):
                if re.fullmatch(r'[0-9a-fA-F]{40}',anterior or ''):aliases[anterior.lower()]=atual
        for item in result:
            if not item.get('direto') and item.get('hash') in aliases:item['hash']=aliases[item['hash']]
    except Exception:pass
    for item in result:item['formato_video']=formatos_video(item.get('formato'),item.get('versao'))
    return result

def chave_episodio(dados):
    if dados.get('tipo')=='movie':return None
    temporada,numero=dados.get('temporada'),dados.get('numero')
    if isinstance(temporada,int) and temporada>=0 and isinstance(numero,int) and numero>0:return temporada,numero
    texto=' '.join(str(dados.get(k) or '') for k in ('episodio','arquivo','versao','nome'))
    m=re.search(r'(?i)S(\d{1,2})[ ._-]*E(\d{1,3})(?!\d)',texto) or re.search(r'(?i)\bT(\d{1,2})[ ._-]*E(\d{1,3})\b',texto)
    if m and int(m.group(2))>0:return int(m.group(1)),int(m.group(2))
    return None

def tipo_ficha(item,grupo,metadata):
    for tipo in (metadata.get('tipo'),item.get('tipo')):
        if tipo in ('movie','tv'):return tipo
    tipos={x.get('tipo') for x in grupo if x.get('tipo') in ('movie','tv')}
    if len(tipos)==1:return tipos.pop()
    if any(x.get('animefire_titulo') for x in grupo):return 'tv'
    return ''

# MinhaFlix: modo de reproducao persistente v1
def historico_catalogo():
    with closing(player.db()) as c:
        assistir_temporario.preparar_historico_modo(c)
        rows=c.execute('SELECT c.id,c.titulo,c.pagina,c.fonte,c.imagem,c.episodio,c.arquivo,c.hash,h.posicao,h.duracao,h.atualizado,m.modo FROM historico_contexto c JOIN historico h ON h.id=c.id LEFT JOIN historico_modo m ON m.id=h.id WHERE h.posicao>0 ORDER BY h.atualizado DESC').fetchall()
    return [{'id':r[0],'titulo':r[1],'pagina':r[2],'fonte':r[3],'imagem':r[4],'episodio':r[5],'arquivo':r[6],'hash':r[7],'historico':{'posicao':r[8],'duracao':r[9],'atualizado':r[10],'modo_reproducao':r[11]}} for r in rows]

def compor_episodios(item,versions,videos,metadata,historico, paginas=None):
    groups={}
    def group(key):return groups.setdefault(key,{'temporada':key[0],'numero':key[1],'nome':'','sinopse':'','imagem':'','versoes':[],'videos':[],'historico':None})
    for pagina in paginas or [item['pagina']]:
        aid=animefire_direto.catalogo.slug_id(pagina)
        if aid:
            try:
                for ep in animefire_direto.catalogo.episodes(aid):
                    key=(ep.get('season') or 1,ep.get('number') or 0)
                    if key[1]<1:continue
                    dest=group(key);dest.update(nome=ep.get('title') or '',sinopse=ep.get('synopsis') or '',imagem=ep.get('still_src') or '')
            except (OSError,sqlite3.Error):pass
        info=tmdb_dados.resultado(pagina)
        for ep in info.get('episodios') or []:
            key=(ep.get('temporada') or 1,ep.get('numero') or 0)
            if key[1]>0:
                dest=group(key)
                for field in ('nome','sinopse','imagem'):
                    if not dest[field]:dest[field]=ep.get(field) or ''
    for ep in metadata.get('episodios') or []:
        key=(ep.get('temporada') or 1,ep.get('numero') or 0)
        if key[1]<1:continue
        dest=group(key)
        for field in ('nome','sinopse','imagem'):
            if not dest[field]:dest[field]=ep.get(field) or ''
    for v in versions:
        key=chave_episodio(v)
        if key:group(key)['versoes'].append(v)
    for v in versions:
        if v.get('pacote_episodios') and v.get('temporada'):
            for key,dest in groups.items():
                if key[0]==v['temporada'] and v not in dest['versoes']:dest['versoes'].append(v)
    for v in videos:
        key=chave_episodio(v)
        if key:group(key)['videos'].append(v)
    for v in historico:
        key=chave_episodio(v)
        if key:
            dest=group(key);hist=v.get('historico')
            if hist and (not dest['historico'] or hist['atualizado']>dest['historico']['atualizado']):dest['historico']=hist
    return [groups[k] for k in sorted(groups)]

TAMANHO_PAGINA_WEB=48

def grupo_busca(group,termo,cache):
    if not termo:return True
    nomes=set()
    campos=set()
    for x in group:
        info=cache.get(x.get('pagina',''),{})
        nomes.update((x.get('nome'),info.get('titulo'),info.get('titulo_original')))
        campos.update(x.get(k) for k in ('fonte','idioma','qualidade','formato','versao','episodio'))
        campos.update(info.get(k) for k in ('sinopse','data'))
        campos.update(x.get('generos') or ())
        campos.update(info.get('generos') or ())
        campos.update(valor for par in info.get('elenco_busca', ()) for valor in par)
    normal=catalogo_grupos.normal
    return any(termo in normal(str(valor)) for valor in nomes if valor) or any(
        termo in normal(str(valor)) for valor in campos if valor)

ATOR_CACHE={}
def obras_ator(ator):
    if not ator:return set()
    key=catalogo_grupos.normal(ator);cached=ATOR_CACHE.get(key)
    if cached and cached[0]>time.monotonic():return cached[1]
    if not tmdb_dados.KEY:return set()
    pessoas=tmdb_dados.buscar('/search/person',{'query':ator,'language':'pt-BR','include_adult':'false'}).get('results',[])
    pessoa=next((p for p in pessoas if catalogo_grupos.normal(p.get('name',''))==key),None)
    if not pessoa:return set()
    dados=tmdb_dados.buscar('/person/'+str(pessoa['id'])+'/combined_credits',{'language':'pt-BR'})
    obras=set()
    for x in dados.get('cast',[]):
        for name in (x.get('title'),x.get('original_title'),x.get('name'),x.get('original_name')):
            if name:obras.add(catalogo_grupos.normal(name))
    ATOR_CACHE[key]=(time.monotonic()+3600,obras)
    return obras

def grupo_ator(group,ator,obras):
    if not ator:return True
    chave=catalogo_grupos.normal(ator)
    for x in group:
        if catalogo_grupos.normal(catalogo_grupos.nome_base(x.get('nome',''))) in obras:return True
        info=tmdb_dados.resumo(x.get('pagina',''))
        if any(chave in catalogo_grupos.normal(nome) for nome,_ in info.get('elenco_busca', ())):return True
    return False

def nome_grupo(group):
    nome=group[0].get('nome','')
    if any(catalogo_grupos.tipo(x)=='tv' for x in group):nome=catalogo_grupos.nome_base(nome)
    return re.sub(r'\s*\((?:19|20)\d{2}\)\s*$', '', nome).strip()

def grupo_e_anime(group):
    return any(x.get('fonte') in ('AnimeFire','AnimesTorrents') or x.get('animefire_titulo') or any(str(g).strip().casefold()=='anime' for g in (x.get('generos') or [])) for x in group)

def grupo_genero(group,genero):
    anime=grupo_e_anime(group)
    if not genero:return not anime
    if genero=='anime':return anime
    if anime:return False
    return any(str(i)==genero for x in group for i in (x.get('genero_ids') or []))


def grupo_tipo(group,tipo):
    if tipo not in ('','movie','tv'):raise ValueError('Tipo inválido')
    if not tipo:return True
    tipos={x.get('tipo') for x in group if x.get('tipo') in ('movie','tv')}
    if not tipos:tipos={catalogo_grupos.tipo(x) for x in group}
    return tipo in tipos

def catalogo_pagina(params,offset,tamanho,roku=False):
    tipo=params.get('tipo',[''])[0]
    ordem=params.get('ordem',['nome'])[0]
    if tipo not in ('','movie','tv'):raise ValueError('Tipo inválido')
    if ordem not in ('nome','nota','data'):raise ValueError('Ordenação inválida')
    termo=catalogo_grupos.normal(params.get('busca',[''])[0][:200])
    genero=params.get('genero',[''])[0][:30]
    ator=params.get('ator',[''])[0].strip()[:120]
    if genero=='adam_driver':ator='Adam Driver';genero=''
    streaming=params.get('streaming',[''])[0][:30]
    saga=params.get('saga',[''])[0][:40]
    apenas_favoritos=params.get('favoritos',['0'])[0]=='1'
    guardadas=favoritos.datas() if apenas_favoritos else {}
    groups,_=grupos_catalogo(itens_catalogo())
    with tmdb_dados.LOCK:cache_tmdb=tmdb_dados.CACHE.copy() if termo or saga else {}
    obras=obras_ator(ator)
    originais,streaming_carregando,streaming_erro=streaming_catalogo.dados(streaming)
    generos={'anime':'Anime'} if offset==0 and not roku else {}
    listar_generos=bool(generos)
    selecionados=[]
    for group in groups:
        if listar_generos and not grupo_e_anime(group):
            for x in group:
                for gid,nome in zip(x.get('genero_ids') or (),x.get('generos') or ()):
                    generos[str(gid)]=nome
        adicionado=favoritos.adicionado_em(group,guardadas) if apenas_favoritos else None
        if apenas_favoritos and adicionado is None:continue
        if not grupo_genero(group,genero) or not grupo_tipo(group,tipo):continue
        if not grupo_busca(group,termo,cache_tmdb):continue
        if not sagas_catalogo.corresponde(group,saga,cache_tmdb):continue
        if not grupo_ator(group,ator,obras):continue
        if streaming and not streaming_catalogo.corresponde(group,originais):continue
        selecionados.append((nome_grupo(group),group,adicionado))
    selecionados.sort(key=lambda c:(c[0].casefold(),c[1][0]['fonte'],c[1][0]['pagina']))
    if apenas_favoritos:selecionados.sort(key=lambda c:c[2],reverse=True)
    elif ordem=='nota':selecionados.sort(key=lambda c:(c[1][0].get('nota') is not None,c[1][0].get('nota') or 0),reverse=True)
    elif ordem=='data':selecionados.sort(key=lambda c:c[1][0].get('data') or '',reverse=True)
    cards=[]
    for nome,group,_ in selecionados[offset:offset+tamanho]:
        x=group[0]
        if roku:
            card={k:x.get(k) for k in ('pagina','fonte','imagem','nota','data','tipo')}
            card.update(nome=nome,total=sum(not y.get('redecanais_metadados') for y in group),
                        generos=x.get('generos') or [],genero_ids=x.get('genero_ids') or [])
        else:
            card={'versoes':[{'nome':nome, **{k:x.get(k) for k in ('pagina','fonte','imagem','id','hash','animefire_titulo')}}],'repetido':False}
        cards.append(card)
    total=len(selecionados)
    mais=offset+tamanho<total
    dados={'total':total,'streaming_carregando':streaming_carregando,'streaming_erro':bool(streaming_erro)}
    if roku:return dict(dados,itens=cards,pagina=offset//tamanho,mais=mais)
    return dict(dados,cards=cards,proximo=offset+tamanho if mais else None,generos=generos)

def disponibilidade_qbittorrent():
    with LOCK:ativos=json.loads(api('torrents/info'))
    disponiveis={}
    for t in ativos:
        valor=t.get('availability')
        if isinstance(valor,(int,float)) and not isinstance(valor,bool) and 0<=valor<1:
            for h in (t.get('hash',''),t.get('infohash_v1',''),(t.get('infohash_v2','') or '')[:40]):
                if h:disponiveis[str(h).lower()]=valor
    return disponiveis

def revisao_seeds_lista(offset=0,categoria='zero'):
    if categoria not in ('zero','sem_resposta','disponibilidade'):raise ValueError('Categoria inválida')
    if categoria=='disponibilidade':
        disponiveis=disponibilidade_qbittorrent()
        encontrados=[];vistos=set()
        for x in itens():
            if x.get('direto'):continue
            link=x.get('link','');key=(x.get('pagina'),link);h=revisar_seeds.hash_link(link)
            if key in vistos or h not in disponiveis:continue
            vistos.add(key)
            encontrados.append({'id':x['id'],'nome':x['nome'],'fonte':x['fonte'],'episodio':x.get('episodio',''),'qualidade':x.get('qualidade',''),'tamanho':x.get('tamanho',''),'disponibilidade':disponiveis[h],'categoria':categoria})
        encontrados.sort(key=lambda x:(x['disponibilidade'],x['nome'].casefold(),x['fonte']))
        return {'itens':encontrados[offset:offset+100],'total':len(encontrados),'proximo':offset+100 if offset+100<len(encontrados) else None,'estado':{}}
    with closing(revisar_seeds.db()) as db:
        condicao='seeds=0' if categoria=='zero' else 'seeds IS NULL'
        zeros={h:(t,n,r,l) for h,t,n,r,l in db.execute('SELECT hash,verificado,zeros,respostas,leechers FROM resultados WHERE '+condicao)}
        estado=dict(db.execute('SELECT chave,valor FROM estado'))
    fontes_ativas=set()
    try:
        with LOCK:ativos=json.loads(api('torrents/info'))
        for t in ativos:
            if (t.get('progress') or 0)>=1 or (t.get('availability') or 0)>=1 or (t.get('num_complete') or 0)>0 or (t.get('num_seeds') or 0)>0:
                fontes_ativas.update(str(v).lower() for v in (t.get('hash',''),t.get('infohash_v1',''),(t.get('infohash_v2','') or '')[:40]) if v)
    except Exception:pass
    encontrados=[];vistos=set()
    for x in itens():
        if x.get('direto'):continue
        link=x.get('link','');key=(x.get('pagina'),link)
        if key in vistos:continue
        h=revisar_seeds.hash_link(link)
        if h not in zeros or h in fontes_ativas:continue
        vistos.add(key);when,count,replies,leechers=zeros[h]
        encontrados.append({'id':x['id'],'nome':x['nome'],'fonte':x['fonte'],'episodio':x.get('episodio',''),'qualidade':x.get('qualidade',''),'tamanho':x.get('tamanho',''),'verificado':when,'zeros':count,'respostas':replies,'leechers':leechers,'categoria':categoria})
    encontrados.sort(key=lambda x:(x['leechers'] is None,x['leechers']!=0,-x['zeros'],x['nome'].casefold(),x['fonte']))
    return {'itens':encontrados[offset:offset+100],'total':len(encontrados),'proximo':offset+100 if offset+100<len(encontrados) else None,'estado':estado}

def remover_seeds_selecionados(ids,categoria='zero'):
    if not isinstance(ids,list) or not ids or len(ids)>100 or any(not isinstance(i,str) or not re.fullmatch(r'[0-9a-f]{64}',i) for i in ids):raise ValueError('Seleção inválida')
    with closing(revisar_seeds.db()) as db:zeros={h for (h,) in db.execute('SELECT hash FROM resultados WHERE seeds=0 OR seeds IS NULL')}
    ids=set(ids)
    selecionados=[x for x in itens() if x.get('id') in ids and not x.get('direto')]
    if categoria=='disponibilidade':validos=set(disponibilidade_qbittorrent())
    elif categoria in ('zero','sem_resposta'):validos=zeros
    else:raise ValueError('Categoria inválida')
    if {x['id'] for x in selecionados}!=ids or any(revisar_seeds.hash_link(x.get('link','')) not in validos for x in selecionados):raise ValueError('A lista mudou; atualize e selecione novamente.')
    with closing(sqlite3.connect(DB,timeout=60)) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS seeds_removidos(pagina TEXT NOT NULL,link TEXT NOT NULL,removido REAL NOT NULL,PRIMARY KEY(pagina,link))')
        for x in selecionados:
            page,link=x['pagina'],x['link']
            db.execute('INSERT OR IGNORE INTO seeds_removidos VALUES (?,?,?)',(page,link,time.time()))
            db.execute('DELETE FROM opcoes WHERE pagina=? AND link=?',(page,link))
            db.execute('DELETE FROM links WHERE pagina=? AND link=?',(page,link))
            db.execute('DELETE FROM magnet_indice WHERE pagina=? AND link=?',(page,link))
        db.commit()
        coletar_baixetorrent.shared.export(db)
    with CATALOGO_CACHE_LOCK:CATALOGO_CACHE.update(ate=0,itens=None,grupos=None)
    with CATALOGO_WEB_LOCK:CATALOGO_WEB_SNAPSHOTS.clear()
    return len(selecionados)

PAGE = r'''<!doctype html><html lang="pt-br"><meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8"><title>Draquinhaflix</title><link rel="icon" href="/draquina-icone.ico" type="image/x-icon"><style>
*{box-sizing:border-box}body{margin:0;background:#101116;color:#f5f5f6;font:16px system-ui}header{padding:24px 20px;background:#191b23;position:sticky;top:0;z-index:1}h1{margin:0 0 12px;font-size:25px}h1 span{color:#ed334e}input{width:100%;border:1px solid #444;background:#252833;color:white;padding:13px;border-radius:9px;font-size:16px}main{padding:18px;max-width:1100px;margin:auto}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:12px}.card{background:#252833;border:1px solid #343743;border-radius:12px;overflow:hidden;display:flex;flex-direction:column}.art{height:auto;aspect-ratio:2/3;background:linear-gradient(130deg,#d82140,#402637 65%,#1c1f31);display:flex;align-items:center;justify-content:center;font-size:32px}.art img{width:100%;height:100%;object-fit:cover}.content{padding:12px;display:flex;flex-direction:column;gap:10px;flex:1}.name{font-weight:700;overflow-wrap:anywhere}.status{font-size:13px;color:#bbb}button{background:#e32d49;color:white;border:0;border-radius:7px;padding:10px;font-weight:700;margin-top:auto}button:disabled{opacity:.55}#msg{color:#ffbf83;margin:8px 0 16px}progress{width:100%;height:7px;accent-color:#e32d49}small{color:#aaa}.tabs{display:flex;gap:8px;margin:12px 0}.tabs button{background:#343743;margin:0}.tabs button.ativo{background:#e32d49}.acoes{display:flex;gap:6px;flex-wrap:wrap}.acoes button{margin:0;flex:1}.acoes .excluir{background:#813041}dialog{background:#252833;color:white;border:1px solid #555;border-radius:12px;width:min(92vw,480px);max-height:80vh}dialog::backdrop{background:#000b}dialog h2{font-size:20px;margin:0 0 16px}.opcao{display:block;width:100%;text-align:left;margin:8px 0;background:#393c49}.fechar{background:#555;margin-top:12px}.arquivo{overflow-wrap:anywhere;border-bottom:1px solid #555;padding:10px 0}.elenco{display:flex;gap:12px;overflow-x:auto;padding:8px 0}.ator{width:105px;flex:0 0 105px;font-size:13px}.ator img{width:100px;height:140px;object-fit:cover;border-radius:8px;background:#343743}.ator small{display:block}.detalhe-capa{width:115px;float:left;margin:0 15px 8px 0;border-radius:8px}.filtros{display:flex;gap:12px;margin-top:10px}.filtros select{background:#252833;color:white;padding:8px;border:1px solid #555;border-radius:5px}.ep-info{clear:both;border-top:1px solid #555;padding:10px 0}.ep-info img{width:140px;max-width:40%;border-radius:6px;float:left;margin-right:10px}footer{padding:20px;color:#aaa;font-size:12px}footer a{color:#87c9e7}.card.catalogo-card{cursor:pointer;transition:transform .15s,border-color .15s}.card.catalogo-card:hover,.card.catalogo-card:focus{transform:scale(1.02);border-color:#e32d49;outline:none}.continuar-grid{display:flex;overflow-x:auto;gap:12px;padding:4px 2px 14px}.continuar-grid .card{min-width:145px;max-width:165px;flex:0 0 145px}.ficha{max-width:1050px;margin:auto}.ficha-cabecalho{display:flex;gap:22px;align-items:flex-start}.ficha-poster{width:180px;max-width:35%;border-radius:10px}.ficha-texto{flex:1}.ficha-acoes{display:flex;gap:8px;flex-wrap:wrap;margin:15px 0}.ficha-acoes button{margin:0}.ficha-episodios{display:grid;gap:12px}.ficha-episodio{background:#252833;border-radius:10px;padding:14px;display:flex;gap:14px;align-items:flex-start}.ficha-episodio img{width:145px;max-width:32%;border-radius:8px}.ficha-episodio-conteudo{flex:1}.ficha-episodio p{margin:6px 0}.ficha-episodio .acoes{margin-top:8px}.ficha-episodio .acoes button{flex:initial}.status-progresso{color:#aaa;font-size:.9em}@media(max-width:600px){header{padding:12px}h1{font-size:20px}.ficha-poster{width:115px}.ficha-cabecalho{gap:12px}.ficha-episodio img{width:90px}}
header{padding:8px 20px;background:#191b23;position:sticky;top:0;z-index:10;box-shadow:0 2px 12px #0005}.cabecalho-topo{display:flex;align-items:center;gap:18px;max-width:1500px;margin:auto}.cabecalho-topo h1{font-size:19px;white-space:nowrap;margin:0}.cabecalho-topo .tabs{margin:0;gap:5px}.tabs button{padding:8px 11px;font-size:13px}.menu-servidor{position:relative;margin-left:auto;flex:none}.menu-servidor summary{cursor:pointer;background:#343743;border-radius:7px;padding:8px 11px;font-size:13px;font-weight:700;list-style:none}.menu-servidor summary::-webkit-details-marker{display:none}.menu-servidor summary:after{content:' ▾'}.painel-servidor{position:absolute;top:calc(100% + 8px);right:0;width:min(440px,calc(100vw - 24px));max-height:65vh;overflow:auto;background:#252833;border:1px solid #454957;border-radius:10px;box-shadow:0 8px 30px #000a;padding:14px;z-index:15}.painel-servidor p{margin:10px 0 0;line-height:1.4}.painel-servidor button{margin:0}.barra-catalogo{display:flex;align-items:center;gap:12px;max-width:1500px;margin:8px auto 0}.barra-catalogo input{min-width:0;flex:1;padding:9px 12px}.barra-catalogo .filtros{margin:0;gap:9px;flex:none}.filtros label{font-size:13px;white-space:nowrap}.filtros select{padding:7px;max-width:165px}body.ficha-aberta .barra-catalogo{display:none}@media(max-width:650px){header{padding:7px 10px}.cabecalho-topo{gap:6px;flex-wrap:wrap}.cabecalho-topo h1{font-size:16px;margin-right:auto}.cabecalho-topo .tabs{order:3;width:100%;justify-content:flex-start}.tabs button{padding:7px 10px}.menu-servidor{margin-left:0}.barra-catalogo{gap:6px;align-items:stretch;flex-wrap:wrap;margin-top:6px}.barra-catalogo input{flex:1 1 100%;padding:8px 10px}.barra-catalogo .filtros{width:100%;overflow-x:auto;gap:10px}.filtros select{max-width:130px;padding:5px}.painel-servidor{position:fixed;top:48px;right:10px}.ficha-poster{width:115px}.ficha-cabecalho{gap:12px}.ficha-episodio img{width:90px}}

/* Identidade Draquinhaflix */
body{background:#171323;color:#f7f2ff}header{background:#292039;border-bottom:1px solid #594b73}.marca-draquina{display:flex;align-items:center;gap:9px;letter-spacing:.01em}.marca-draquina img{width:66px;height:44px;object-fit:cover;object-position:center;border-radius:12px;border:2px solid #d5b9ff;flex:none}.marca-draquina span{color:#eee0ff}.marca-draquina small{font-size:15px;color:#caa7f3}.tabs button{background:#46375f}.tabs button.ativo,button{background:#7653a7}.menu-servidor summary{background:#46375f}.painel-servidor,dialog,.card,.ficha-episodio{background:#30263f;border-color:#594b73}.art{background:linear-gradient(140deg,#916ec0,#584577 65%,#292139)}.card.catalogo-card:hover,.card.catalogo-card:focus{border-color:#d7b9ff}.ficha-poster,.art img{box-shadow:0 4px 18px #100b1266}input,.filtros select{background:#392d4e;border-color:#806c9e}.opcao{background:#57466f}.fechar{background:#6b5982}.continuar-grid .card{border-color:#80689c}footer a{color:#dbbfff}.status-progresso,small{color:#d6c9e8}@media(max-width:650px){.marca-draquina img{width:54px;height:36px}.marca-draquina small{font-size:13px}}

progress{accent-color:#ad88dc}.acoes .excluir{background:#684782}.tabs button.ativo:hover,button:hover{filter:brightness(1.12)}.filtros select:focus,input:focus{outline:2px solid #c5a3f1;outline-offset:1px}
.reserva-controle{margin-top:14px}.reserva-controle label{display:block;font-size:13px;margin-bottom:6px}.reserva-controle .acoes{align-items:center}.reserva-controle input{width:90px;flex:0 0 90px;padding:7px}.reserva-controle button{flex:0 0 auto}.reserva-controle small{display:block;margin-top:5px}

.ficha-voltar{margin-bottom:14px;background:#46375f}
.ficha-painel{position:relative;isolation:isolate;display:flex;align-items:end;min-height:390px;padding:clamp(18px,4vw,38px);overflow:hidden;border:1px solid #584468;border-radius:16px;background:#21182f}
.ficha-arte{position:absolute;z-index:-2;inset:0;width:100%;height:100%;object-fit:cover;object-position:center 36%;pointer-events:none}
.ficha-arte-retrato{left:37%;width:63%;object-position:center 28%;mask-image:linear-gradient(90deg,transparent,#000 45%)}
.ficha-painel::after{content:'';position:absolute;z-index:-1;inset:0;background:linear-gradient(90deg,#21182fdf 0%,#21182f66 45%,transparent 85%),linear-gradient(0deg,#21182f 0%,#21182fc2 25%,#21182f33 64%,transparent 85%);pointer-events:none}
.ficha-painel .ficha-texto{width:min(67ch,100%);min-width:0}
.ficha-barra-acoes{margin-top:12px;padding:10px 13px;border:1px solid #584468;border-radius:14px;background:#352747}
.ficha-barra-acoes .ficha-acoes{margin:0}
.ficha-play::before{content:'\25B6';margin-right:.5em}
.ficha-tipo{margin:0 0 6px;color:#d9baff;font-size:.8rem;font-weight:700;letter-spacing:.12em}
.ficha-painel h1{margin:0;font-size:clamp(1.55rem,3.8vw,2.55rem);line-height:1.12}
.ficha-meta,.ficha-estado{color:#e6d8f3;font-size:.9rem}
.ficha-painel p{line-height:1.5}
.ficha-acoes{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start;margin-top:16px}
.ficha-acoes button,.ficha-menu summary{min-height:42px;margin:0;padding:10px 14px;background:#46375f;color:#f7f2ff;font:inherit;font-weight:700;font-size:.88rem;border-radius:8px;cursor:pointer}
.ficha-acoes .ficha-play{background:#e0c6ff;color:#28173d}
.ficha-acoes .ficha-favorito{min-width:42px;padding-inline:9px;font-size:1.22rem;line-height:1}
.ficha-acoes :is(button,summary):focus-visible,.ficha-voltar:focus-visible{outline:2px solid #e1c9ff;outline-offset:2px}
.ficha-menu summary{list-style:none;display:flex;align-items:center;gap:8px}
.ficha-menu summary::-webkit-details-marker{display:none}
.ficha-menu summary::after{content:'▾';opacity:.8}
.ficha-menu[open] summary::after{content:'▴'}
.ficha-menu[open]{flex:1 1 100%}
.ficha-menu[open] summary{width:max-content}
.ficha-menu-lista{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr));gap:8px;margin-top:8px;padding:10px;border:1px solid #584468;border-radius:10px;background:#251c34}
.ficha-menu-lista button{text-align:left;overflow-wrap:anywhere}
.ficha-temporadas{margin-top:24px;scroll-margin-top:130px}
.ficha-temporadas>details>summary{cursor:pointer;min-height:42px;padding:10px 0;font-weight:700}
.ficha-episodio .ficha-acoes{margin:8px 0 0}
.ficha-atualizacao{min-height:1em;margin:6px 0 0;color:#dfcbfa;font-size:.88rem}
.ficha-atualizacao:empty{display:none}
@media(max-width:650px){
 .ficha-painel{min-height:320px;padding-top:96px}
 .ficha-arte-retrato{left:22%;width:78%}
 .ficha-painel::after{background:linear-gradient(90deg,#21182f9e,transparent 80%),linear-gradient(0deg,#21182f 0%,#21182fdf 29%,#21182f55 68%,transparent 94%)}
}

.filtros-ativos{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:7px auto 0;max-width:1500px}
.filtros-ativos[hidden],body.ficha-aberta .filtros-ativos{display:none}
@media(min-width:651px) and (max-width:950px){.barra-catalogo{flex-wrap:wrap}.barra-catalogo input{flex-basis:100%}.barra-catalogo .filtros{max-width:100%;flex-wrap:wrap}}
.filtros-ativos span,.filtros-ativos button{margin:0;padding:5px 10px;border-radius:7px;background:#46375f;font-size:.8rem}
.filtros-ativos button{min-height:34px}
.filtros-ativos button:focus-visible{outline:2px solid #d9baff;outline-offset:1px}
.filtros-ativos .limpar-filtros{background:transparent;border:1px solid #80689c}

#saga-abrir{margin:0;background:#46375f;padding:7px 12px;white-space:nowrap}
#saga-modal{width:min(94vw,920px);max-height:86vh;padding:18px}
.saga-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px}
.saga-card{display:flex;flex-direction:column;align-items:stretch;margin:0;padding:0;overflow:hidden;background:#46375f;text-align:left}
.saga-card .art{width:100%;box-shadow:none}
.saga-card span{padding:9px;line-height:1.3}
.saga-card[aria-pressed="true"]{outline:2px solid #d9baff}
.saga-card:focus-visible,#saga-abrir:focus-visible{outline:2px solid #f0deff;outline-offset:2px}
#saga-remover{margin:0 0 12px;background:#46375f}

.energia-pc{margin-top:14px;border-top:1px solid #594b73;padding-top:10px}
.energia-pc>summary{display:inline-block;margin-bottom:8px}
.energia-pc label{display:block;margin:6px 0;font-size:.85rem}
.energia-pc input{padding:7px 10px}
.energia-pc .acoes{margin-top:10px}
.energia-pc [hidden]{display:none}
#energia-cancelar{background:#57466f}
.filmes-manuais{max-width:780px;margin:0 auto}
.filmes-manuais form{display:grid;gap:8px;margin:0 0 20px}
.filmes-manuais input{width:100%;box-sizing:border-box}
.filmes-manuais form button{justify-self:start}
.filmes-manuais article{padding:12px 0;border-bottom:1px solid #544465}
.filmes-manuais article strong{display:block;margin-bottom:8px}
#manual-midia iframe,#manual-midia video{display:block;width:100%;min-height:220px;background:#101018;border:0;aspect-ratio:16/9}
#manual-dialog{width:min(900px,90vw)}
.importacoes{margin-block:8px}.importacoes summary{cursor:pointer}
.importacao-linha{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:2px 10px;padding:7px 0;border-bottom:1px solid #544465}
.importacao-linha small{grid-column:1/-1}.importacao-linha button{min-width:82px}
</style>
<header><div class="cabecalho-topo"><h1 class="marca-draquina"><img src="/draquina-gatos.jpg" alt="As gatas da Draquinhaflix"><span>Draquinhaflix</span><small>🐾</small></h1><nav class="tabs" aria-label="Navegação principal"><button id="aba-catalogo" class="ativo">Catálogo</button><button id="aba-favoritos">Favoritos</button><button id="aba-continuar">Continuar assistindo</button><button id="aba-downloads">Downloads</button><button id="aba-biblioteca">Vídeos baixados</button><button id="aba-manuais">Filmes manuais</button></nav><details class="menu-servidor"><summary>Servidor</summary><div class="painel-servidor"><button id="atualizar-repositorio" type="button">Buscar novos títulos</button><button id="revisar-seeds" type="button">Revisar torrents com 0 seeds</button><div class="reserva-controle"><label for="reserva-segundos">Reserva de reprodução (segundos)</label><div class="acoes"><input id="reserva-segundos" type="number" min="30" max="300" step="1" inputmode="numeric"><button id="salvar-reserva" type="button">Alterar</button></div><small id="reserva-status" role="status">De 30 a 300 segundos.</small></div><p><small id="espaco-livre" role="status"></small></p><p><small id="estado-repositorio" role="status"></small></p><details class="importacoes"><summary>Importações</summary><div id="controles-importacao"></div><small id="aviso-importacao" role="status"></small></details><p><small id="estado-titulo" role="status"></small></p><details class="energia-pc" id="energia-pc"><summary>Energia do PC</summary><label for="energia-minutos">Desligar em quantos minutos?</label><input id="energia-minutos" type="number" min="1" step="1" inputmode="numeric" value="30"><div class="acoes"><button id="energia-agendar" type="button">Agendar desligamento</button><button id="energia-agora" type="button">Desligar agora</button><button id="energia-cancelar" type="button" hidden>Cancelar desligamento</button></div><p><small id="energia-status" role="status"></small></p></details></div></details></div><div class="barra-catalogo"><input id="busca" placeholder="Buscar título, ator, gênero..." aria-label="Buscar título, ator ou gênero" autocomplete="off"><div class="filtros"><label>Ordenar <select id="ordenar"><option value="nome">Nome</option><option value="nota">Nota IMDb</option><option value="data">Lançamento</option></select></label><label>Tipo <select id="tipo"><option value="">Todos</option><option value="tv">Séries</option><option value="movie">Filmes</option></select></label><label>Gênero <select id="genero"><option value="">Todos</option></select></label><label>Streaming <select id="streaming"><option value="">Todos</option><option value="netflix">Netflix</option><option value="prime">Prime Video</option><option value="disney">Disney+</option><option value="apple">Apple TV+</option><option value="max">Max</option></select></label><button id="saga-abrir" type="button" aria-haspopup="dialog">Sagas</button><select id="saga" hidden aria-label="Saga selecionada"><option value="">Todas</option></select></div></div><div id="filtros-ativos" class="filtros-ativos" aria-label="Filtros ativos" hidden></div></header><main><div id="msg"></div><section id="continuar-area" hidden><h2>Favoritos</h2><div id="continuar-cards" class="continuar-grid"></div></section><section id="ficha-pagina" class="ficha" hidden></section><section id="filmes-manuais" class="filmes-manuais" hidden><h2>Filmes manuais</h2><form id="manual-form"><label for="manual-nome">Título</label><input id="manual-nome" placeholder="Título (ano)" required maxlength="160"><label for="manual-url">Link do filme</label><input id="manual-url" type="url" required maxlength="4096" placeholder="Drive, link direto ou página do filme" aria-describedby="manual-ajuda"><small id="manual-ajuda">Para adicionar um filme de uma pasta do Drive, copie o link do arquivo. Você também pode salvar a pasta para abrir depois.</small><label for="manual-legenda">Link da legenda SRT no Google Drive (opcional)</label><input id="manual-legenda" type="url" maxlength="4096" placeholder="Link do arquivo .srt"><label for="manual-imdb">Identificador IMDb (opcional)</label><input id="manual-imdb" placeholder="tt0286751" maxlength="14"><button type="submit">Salvar</button></form><p id="manual-status" role="status"></p><div id="manual-lista"></div></section><div id="catalogo-area"><p><small id="total">Pantufando 🐾</small></p><div class="grid" id="lista"></div><div id="sentinela-catalogo" style="height:1px"></div><p id="estado-carregamento" role="status"></p><button id="carregar-mais" type="button" hidden>Carregar mais</button></div></main><footer><a href="https://www.themoviedb.org/"><img src="/tmdb-logo.svg" alt="TMDB" style="width:80px;height:auto;vertical-align:middle"></a> · This product uses the TMDB API but is not endorsed or certified by TMDB.</footer><dialog id="saga-modal" aria-labelledby="saga-titulo"><h2 id="saga-titulo">Sagas</h2><div id="saga-cards" class="saga-cards"></div><form method="dialog"><button class="fechar">Fechar</button></form></dialog><dialog id="modal"><h2 id="modal-titulo"></h2><div id="opcoes"></div><button class="fechar" id="fechar">Fechar</button></dialog><dialog id="player-modal"><h2 id="player-titulo"></h2><p id="player-info"></p><video id="video" controls playsinline preload="metadata" style="width:100%;background:black"></video><div class="acoes"><label>Legenda <select id="legenda-selecionada"><option value="">Sem legenda</option></select></label><label>Ajuste (segundos) <input id="legenda-ajuste" type="number" min="-600" max="600" step="0.5" value="0" style="width:80px"></label></div><button id="player-inicio" type="button" class="fechar">Começar do zero</button><button id="player-fechar" class="fechar">Fechar player</button></dialog><script src="/hls.min.js"></script><script>
let itens=[], downloads={}, streams={}, biblioteca=[], aba='catalogo'; const lista=document.querySelector('#lista'), msg=document.querySelector('#msg');
function generosLista(){let sel=document.querySelector('#genero'),anterior=sel.value,map=new Map();for(let x of itens){if(x.anime)continue;(x.genero_ids||[]).forEach((id,i)=>map.set(String(id),(x.generos||[])[i]||String(id)))}let op=[...map.entries()].sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));sel.replaceChildren(new Option('Todos',''),new Option('Anime','anime'));for(let [id,nome] of op)sel.add(new Option(nome,id));sel.add(new Option('Adam Driver','adam_driver'));sel.value=anterior}function ordenarGrupos(grupos){let o=document.querySelector('#ordenar').value;grupos.sort((a,b)=>{let x=a[0],y=b[0];if(o==='nota'){if(x.nota==null||y.nota==null){if(x.nota!=null)return -1;if(y.nota!=null)return 1}else if(x.nota!==y.nota)return y.nota-x.nota}if(o==='data'){if(!x.data||!y.data){if(x.data)return -1;if(y.data)return 1}else if(x.data!==y.data)return y.data.localeCompare(x.data)}return (x.nome||x.titulo).localeCompare(y.nome||y.titulo,'pt-BR')});return grupos}
async function atualizar(){if(aba==='catalogo'){try{let r=await fetch('/api/catalogo-status');if(r.ok)downloads=await r.json()}catch(e){}return}try{let r=await fetch('/api/lista');if(!r.ok)throw Error(await r.text());let d=await r.json();itens=d.itens;downloads=d.downloads;streams=d.streams||{};generosLista();msg.textContent='';render()}catch(e){msg.textContent='Não foi possível atualizar: '+e.message}}
async function atualizarEspaco(){try{let r=await fetch('/api/espaco');if(!r.ok)throw Error();let d=await r.json();let g=n=>(n/1073741824).toFixed(1);document.querySelector('#espaco-livre').textContent='Servidor ('+d.servidor.caminho+'): '+g(d.servidor.livre)+' GB livres · Vídeos ('+d.videos.caminho+'): '+g(d.videos.livre)+' GB livres'}catch(e){document.querySelector('#espaco-livre').textContent='Espaço livre indisponível'}}atualizarEspaco();setInterval(atualizarEspaco,60000);
const controlesImportacao=document.querySelector('#controles-importacao');
const avisoImportacao=document.querySelector('#aviso-importacao');
const importacoesEmAlteracao=new Set(), elementosImportacao=new Map();
function mostrarControlesImportacao(dados){
    for(const d of dados||[]){
        if(importacoesEmAlteracao.has(d.id))continue;
        let item=elementosImportacao.get(d.id);
        if(!item){
            const linha=document.createElement('div');linha.className='importacao-linha';
            const nome=document.createElement('span');nome.textContent=d.nome;
            const controle=document.createElement('button');controle.type='button';
            const estado=document.createElement('small');
            linha.append(nome,controle,estado);controlesImportacao.append(linha);
            item={controle,estado};elementosImportacao.set(d.id,item);
        }
        const {controle,estado}=item;
        controle.textContent=d.pausada?'Continuar':'Pausar';
        controle.setAttribute('aria-label',controle.textContent+' importação de '+d.nome);
        controle.disabled=d.estado==='pausando';
        estado.textContent=d.mensagem;
        controle.onclick=async()=>{
            if(importacoesEmAlteracao.has(d.id))return;
            importacoesEmAlteracao.add(d.id);controle.disabled=true;avisoImportacao.textContent='';
            try{
                const atualizado=await pedido('/api/importacoes',{fonte:d.id,pausada:!d.pausada});
                importacoesEmAlteracao.delete(d.id);
                mostrarControlesImportacao([atualizado]);
            }catch(e){
                importacoesEmAlteracao.delete(d.id);controle.disabled=false;
                avisoImportacao.textContent='Não foi possível alterar '+d.nome+'. '+e.message;
            }
        };
    }
}
async function estadoRepositorio(){
    try{
        const r=await fetch('/api/atualizacao');
        if(!r.ok)throw Error(await r.text());
        const d=await r.json();
        document.querySelector('#estado-repositorio').textContent='Planeta: '+d.planeta.mensagem+' · BaixeTorrent: '+d.baixe.mensagem+' · AnimesTorrents: '+d.anime.mensagem+' · Torrent Filmes HD: '+d.torrenthd.mensagem+' · ApacheTorrents: '+d.apache.mensagem+' · FilmeFlix: '+d.filmeflix.mensagem+' · AnimeFire: '+d.animefire.mensagem+(d.embedy?' · EmbedyPlayer: '+d.embedy.mensagem:'');
        mostrarControlesImportacao(d.controles);
    }catch(e){
        document.querySelector('#estado-repositorio').textContent='Não foi possível consultar atualização: '+e.message;
    }
}
const painelEnergia=document.querySelector('#energia-pc');
const minutosEnergia=document.querySelector('#energia-minutos');
const estadoEnergia=document.querySelector('#energia-status');
const cancelarEnergia=document.querySelector('#energia-cancelar');
const botoesEnergia=[document.querySelector('#energia-agendar'),document.querySelector('#energia-agora'),cancelarEnergia];
let energiaOcupada=false;
function mostrarEnergia(d){
    cancelarEnergia.hidden=!d.quando;
    const horario=d.quando?new Date(d.quando*1000).toLocaleString('pt-BR'):'';
    estadoEnergia.textContent=d.erro||(d.executando?'Desligamento solicitado ao Windows.':horario?'Desligamento agendado para '+horario+'.':'Nenhum desligamento agendado.');
}
async function consultarEnergia(){
    if(!painelEnergia.open||energiaOcupada)return;
    try{
        const r=await fetch('/api/energia-pc');
        if(!r.ok)throw Error();
        const d=await r.json();
        if(!energiaOcupada)mostrarEnergia(d);
    }catch(e){estadoEnergia.textContent='Não foi possível consultar o desligamento.'}
}
async function alterarEnergia(acao){
    if(energiaOcupada)return;
    const minutos=minutosEnergia.valueAsNumber;
    if(acao==='agendar'&&(!minutosEnergia.validity.valid||!Number.isSafeInteger(minutos)||minutos<1)){
        estadoEnergia.textContent='Informe um número inteiro de minutos maior que zero.';
        minutosEnergia.focus();
        return;
    }
    if(acao==='agora'&&!confirm('Desligar o PC que hospeda a Draquinhaflix? A reprodução e as tarefas em andamento serão interrompidas.'))return;
    if(acao==='agendar'&&!confirm('Desligar o PC em '+minutos+' min? Este horário substitui qualquer agendamento feito pelo site.'))return;
    energiaOcupada=true;
    for(const botao of botoesEnergia)botao.disabled=true;
    try{
        mostrarEnergia(await pedido('/api/energia-pc',{acao,minutos:acao==='agendar'?minutos:null}));
    }catch(e){estadoEnergia.textContent=e.message}
    finally{
        energiaOcupada=false;
        for(const botao of botoesEnergia)botao.disabled=false;
    }
}
for(const [i,acao] of ['agendar','agora','cancelar'].entries())botoesEnergia[i].onclick=()=>alterarEnergia(acao);
painelEnergia.addEventListener('toggle',consultarEnergia);
setInterval(consultarEnergia,5000);
async function carregarReserva(){try{let r=await fetch('/api/reserva-streaming');if(!r.ok)throw Error();let d=await r.json();document.querySelector('#reserva-segundos').value=d.segundos}catch(e){document.querySelector('#reserva-status').textContent='Não foi possível consultar a reserva.'}}
document.querySelector('#salvar-reserva').onclick=async()=>{let input=document.querySelector('#reserva-segundos'),status=document.querySelector('#reserva-status');if(!input.validity.valid||!input.value){status.textContent='Informe um número inteiro de 30 a 300 segundos.';return}try{let d=await pedido('/api/reserva-streaming',{segundos:Number(input.value)});input.value=d.segundos;status.textContent='Reserva salva: '+d.segundos+' segundos. Vale para novas reproduções.'}catch(e){status.textContent='Não foi possível salvar: '+e.message}};carregarReserva();
document.querySelector('#atualizar-repositorio').onclick=async()=>{try{let r=await fetch('/api/atualizar-repositorio',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});if(!r.ok)throw Error(await r.text());await estadoRepositorio()}catch(e){document.querySelector('#estado-repositorio').textContent='Erro: '+e.message}};estadoRepositorio();setInterval(estadoRepositorio,5000);
function mudarAba(nome){document.body.classList.remove('ficha-aberta');document.querySelector('#ficha-pagina').hidden=true;document.querySelector('#catalogo-area').hidden=nome==='manuais';document.querySelector('#filmes-manuais').hidden=nome!=='manuais';document.querySelector('#continuar-area').hidden=nome!=='catalogo';if(nome!==aba){geracaoCatalogo++;if(controladorCatalogo)controladorCatalogo.abort();botaoMais.hidden=true;estadoCarga.textContent=''}aba=nome;document.querySelector('#ordenar').closest('label').style.display=nome==='favoritos'?'none':'';mostrarFiltrosAtivos();document.querySelector('#aba-catalogo').classList.toggle('ativo',nome==='catalogo');document.querySelector('#aba-favoritos').classList.toggle('ativo',nome==='favoritos');document.querySelector('#aba-continuar').classList.toggle('ativo',nome==='continuar');document.querySelector('#aba-downloads').classList.toggle('ativo',nome==='downloads');document.querySelector('#aba-biblioteca').classList.toggle('ativo',nome==='biblioteca');document.querySelector('#aba-manuais').classList.toggle('ativo',nome==='manuais');if(nome==='manuais')mostrarFilmesManuais();else if(nome==='continuar')mostrarContinuar();else if(nome==='biblioteca')carregarBiblioteca();else if(nome==='downloads')atualizar();else {iniciarCatalogo();if(nome==='catalogo')carregarContinuar()}}
document.querySelector('#aba-favoritos').onclick=()=>mudarAba('favoritos');document.querySelector('#aba-continuar').onclick=()=>mudarAba('continuar');document.querySelector('#aba-biblioteca').onclick=()=>mudarAba('biblioteca');document.querySelector('#aba-catalogo').onclick=()=>mudarAba('catalogo');document.querySelector('#aba-downloads').onclick=()=>mudarAba('downloads');
const manualChave='draquinhaflix.filmesManuais.v1';
const manualForm=document.querySelector('#manual-form');
const manualLista=document.querySelector('#manual-lista');
const manualStatus=document.querySelector('#manual-status');
function prepararCadastroManual(filme){
    document.querySelector('#manual-nome').value=filme.nome;
    document.querySelector('#manual-url').value=filme.url;
    document.querySelector('#manual-legenda').value=filme.legenda||'';
    document.querySelector('#manual-imdb').value=filme.imdb_id||'';
    document.querySelector('#manual-nome').focus();
}

async function mostrarFilmesManuais(){
    try{
        const resposta=await fetch('/api/filmes-manuais');
        if(!resposta.ok)throw Error('Falha ao carregar os filmes do servidor.');
        const filmes=await resposta.json();
        manualLista.replaceChildren();
        for(const filme of filmes){
            const linha=document.createElement('article');
            texto('strong',filme.nome,linha);
            const acoes=document.createElement('div');
            acoes.className='acoes';
            botaoAcao('Ver no catálogo',()=>{
                mudarAba('catalogo');
                abrirFicha({pagina:filme.pagina,nome:filme.nome});
            },acoes);
            botaoAcao('Editar',()=>prepararCadastroManual(filme),acoes);
            botaoAcao('Remover',async()=>{
                if(!confirm('Remover esta fonte do catálogo?'))return;
                try{
                    await pedido('/api/filmes-manuais',{acao:'remover',id:filme.id});
                    await mostrarFilmesManuais();
                    manualStatus.textContent='Fonte removida.';
                }catch(e){manualStatus.textContent=e.message}
            },acoes);
            linha.append(acoes);
            manualLista.append(linha);
        }
        const legados=JSON.parse(localStorage.getItem(manualChave)||'[]');
        for(const filme of Array.isArray(legados)?legados:[]){
            if(!filme?.url||filmes.some(f=>f.url===filme.url))continue;
            const linha=document.createElement('article');
            texto('strong',filme.nome+' · salvo neste navegador',linha);
            const link=new URL(filme.url);
            if(link.origin==='https://drive.google.com'){
                botaoAcao('Preparar cadastro no catálogo',()=>prepararCadastroManual(filme),linha);
            }else if(['http:','https:'].includes(link.protocol)){
                const abrir=document.createElement('a');
                abrir.href=link.href;abrir.target='_blank';abrir.rel='noopener noreferrer';
                abrir.textContent='Abrir link original';linha.append(abrir);
            }
            manualLista.append(linha);
        }
        manualStatus.textContent=manualLista.childElementCount?'':'Nenhum filme adicionado.';
    }catch(e){manualStatus.textContent=e.message}
}

manualForm.addEventListener('submit',async event=>{
    event.preventDefault();
    const button=manualForm.querySelector('button');
    button.disabled=true;
    manualStatus.textContent='Verificando o vídeo no Drive…';
    try{
        await pedido('/api/filmes-manuais',{acao:'salvar',
            nome:document.querySelector('#manual-nome').value,
            url:document.querySelector('#manual-url').value,
            legenda:document.querySelector('#manual-legenda').value,
            imdb:document.querySelector('#manual-imdb').value});
        manualForm.reset();
        await mostrarFilmesManuais();
        manualStatus.textContent='Filme incluído no catálogo. Buscando os metadados.';
    }catch(e){manualStatus.textContent=e.message}
    finally{button.disabled=false}
});
document.querySelector('#aba-manuais').onclick=()=>mudarAba('manuais');

function estado(t){if(t.progress>=1&&t.extracao?.estado==='em_andamento')return 'Extraindo arquivos';if(t.progress>=1&&t.extracao?.estado==='erro')return 'Erro ao extrair: '+t.extracao.mensagem;let st=t.state||'';if(st.startsWith('stopped')||st.startsWith('paused'))return 'Pausado';if(st==='metaDL'||st==='forcedMetaDL')return 'Buscando metadados';if(st.toLowerCase().includes('error')||st==='missingFiles')return 'Erro no download';if(t.progress>=1)return 'Concluído';if(st.toLowerCase().includes('stalled'))return 'Aguardando fontes';return 'Em andamento'}
async function acao(item,tipo,botao){if(tipo==='excluir'&&!confirm('Excluir este download e apagar os arquivos baixados do PC? Esta ação pode ser irreversível.'))return;botao.disabled=true;try{let r=await fetch('/api/controle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({hash:item.hash,acao:tipo})});let d=await r.json();if(!r.ok)throw Error(d.erro||'Falha no qBittorrent');await atualizar();if(fichaAtual)await recarregarFicha(fichaAtual)}catch(e){alert(e.message);botao.disabled=false}}
const modal=document.querySelector('#modal');document.querySelector('#fechar').onclick=()=>modal.close();
function descricao(item){let formato=item.formato_video||((item.formato||'').match(/^(mkv|mp4|m4v|mov|avi|webm)$/i)||[])[0]||'não informado';const [t,e]=chaveFonteSerie(item);const episodio=t<999?(e<9999?'T'+String(t).padStart(2,'0')+' E'+String(e).padStart(2,'0'):'Temporada '+t):item.episodio;return [episodio,(item.direto?'Download direto: ':'Torrent: ')+item.fonte+(item.provedor?' ('+item.provedor+')':''),item.idioma,item.qualidade,(item.formato&&!/^(mkv|mp4|m4v|mov|avi|webm)$/i.test(item.formato)?item.formato:''),'Formato: '+formato,item.tamanho].filter(Boolean).join(' · ')}
async function baixar(item,botao){botao.disabled=true;try{let r=await fetch('/api/baixar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:item.id})});let data=await r.json();if(!r.ok)throw Error(data.erro);if(modal.open)modal.close();await atualizar();if(fichaAtual){await recarregarFicha(fichaAtual)}else if(aba==='catalogo'){botao.textContent='Já adicionado';botao.disabled=true}}catch(e){alert(e.message);botao.disabled=false}}
async function revisarTitulo(item,botao,aviso){
    if(!aviso){document.querySelector('.menu-servidor').open=true;aviso=document.querySelector('#estado-titulo')}
    botao.disabled=true;
    try{
        let dados=await pedido('/api/revisar-titulo',{pagina:item.pagina});
        while(true){
            aviso.textContent=dados.mensagem;
            if(dados.estado==='concluida'||dados.estado==='erro'){
                await atualizar();
                if(fichaAtual===item)await recarregarFicha(item,dados.mensagem);
                break;
            }
            await new Promise(resolve=>setTimeout(resolve,5000));
            dados=await pedido('/api/status-titulo',{pagina:item.pagina});
        }
    }catch(e){aviso.textContent=e.message}
    finally{botao.disabled=false}
}

async function detalhes(item){document.querySelector('#modal-titulo').textContent=item.nome||item.titulo;let box=document.querySelector('#opcoes');box.replaceChildren();let estado=document.createElement('p');estado.textContent='Pantufando 🐾';box.append(estado);if(!modal.open)modal.showModal();let pagina=item.pagina;async function carregar(){try{let r=await fetch('/api/tmdb?url='+encodeURIComponent(pagina));let d=await r.json();if(!modal.open||document.querySelector('#modal-titulo').textContent!==(item.nome||item.titulo))return;if(d.estado==='pendente'){estado.textContent='Buscando informações no TMDB...';setTimeout(carregar,3000);return}box.replaceChildren();if(d.estado!=='pronto'){estado.textContent='Informações não encontradas no TMDB.';box.append(estado);return}if(d.imagem){let capa=document.createElement('img');capa.className='detalhe-capa';capa.src=d.imagem;capa.alt='';box.append(capa)}let meta=document.createElement('p');meta.textContent=[d.nota!=null?'IMDb ★ '+Number(d.nota).toFixed(1)+(d.imdb_votos!=null?' ('+Number(d.imdb_votos).toLocaleString('pt-BR')+' votos)':''):'IMDb: sem nota disponível',d.duracao?d.duracao+' min':'',(d.generos||[]).join(', '),d.data||''].filter(Boolean).join(' · ');box.append(meta);let sin=document.createElement('p');sin.textContent=d.sinopse||'Sinopse não disponível.';box.append(sin);let clear=document.createElement('div');clear.style.clear='both';box.append(clear);if(d.episodios&&d.episodios.length){let h=document.createElement('h3');h.textContent='Episódios';box.append(h);let aviso=document.createElement('small');aviso.textContent='Informações do TMDB; os episódios podem não estar baixados.';box.append(aviso);for(let ep of d.episodios){let div=document.createElement('div');div.className='ep-info';if(ep.imagem){let img=document.createElement('img');img.src=ep.imagem;img.loading='lazy';img.alt='';div.append(img)}let nome=document.createElement('strong');nome.textContent='Episódio '+ep.numero+' — '+(ep.nome||'');div.append(nome);let sin=document.createElement('p');sin.textContent=ep.sinopse||'Sinopse indisponível.';div.append(sin);box.append(div)}}if(d.elenco&&d.elenco.length){let h=document.createElement('h3');h.textContent='Elenco';box.append(h);let galeria=document.createElement('div');galeria.className='elenco';for(let a of d.elenco){let bloco=document.createElement('div');bloco.className='ator';if(a.imagem){let foto=document.createElement('img');foto.src=a.imagem;foto.loading='lazy';foto.alt='';bloco.append(foto)}let nome=document.createElement('strong');nome.textContent=a.nome;bloco.append(nome);let papel=document.createElement('small');papel.textContent=a.personagem;bloco.append(papel);galeria.append(bloco)}box.append(galeria)}let cred=document.createElement('small');cred.textContent='Dados e imagens: TMDB';box.append(cred)}catch(e){estado.textContent='Não foi possível carregar os detalhes.'}}carregar()}
async function escolherAnimeFire(item,modo='baixar'){try{let r=await fetch('/api/animefire/episodios?url='+encodeURIComponent(item.pagina));if(!r.ok)throw Error('Falha ao carregar episódios');let op=await r.json();if(!op.length){alert('Nenhum episódio disponível neste título.');return}escolher(op,modo)}catch(e){alert(e.message)}}
function chaveFonteSerie(v){
    const alvo=v.episodio_alvo;
    if(alvo)return alvo;
    if(v.pacote_episodios)return [v.temporada||999,9999];
    if(Number.isInteger(v.numero)&&v.numero>0)return [v.temporada??999,v.numero];
    return chaveHistorico(v)||[v.temporada||999,9999];
}
function compararFontes(a,b,serie){
    if(serie){
        const [ta,ea]=chaveFonteSerie(a.item),[tb,eb]=chaveFonteSerie(b.item);
        if(ta!==tb||ea!==eb)return ta-tb||ea-eb;
    }
    return Number(!!b.item.direto)-Number(!!a.item.direto)||(b.seeds??-1)-(a.seeds??-1)||a.ordem-b.ordem;
}
function escolher(variantes,modo='baixar',retomar=false,serie=variantes.some(v=>v.tipo==='tv'||v.temporada>0||v.episodio)){variantes=variantes.map((item,ordem)=>({item,ordem})).sort((a,b)=>compararFontes(a,b,serie)).map(x=>x.item);document.querySelector('#modal-titulo').textContent=({streaming:'Escolher fonte',assistir:'Escolher fonte para baixar antes',baixar:'Escolher fonte para baixar no PC'})[modo]||variantes[0].nome;let box=document.querySelector('#opcoes');box.replaceChildren();let magneticos=[],todas=[];for(let item of variantes){let botao=document.createElement('button');botao.className='opcao';let existente=!!(item.download||downloads[item.hash]);let label=descricao(item)+(existente?' · Já adicionado':'');botao.textContent=label;botao.disabled=modo==='baixar'&&existente;botao.onclick=()=>modo==='assistir'||modo==='streaming'?assistirAgora(item,modo==='streaming',retomar):baixar(item,botao);box.append(botao);let entrada={item,botao,existente,ordem:todas.length,seeds:null};todas.push(entrada);if(item.hash&&!item.direto){botao.textContent=label+' · Seeds: consultando';magneticos.push(entrada)}}if(!modal.open)modal.showModal();if(magneticos.length)buscarSeeds(variantes[0].pagina,magneticos,box,todas,serie)}
function ordenarFontesPorSeeds(box,todas,serie){let ordenadas=[...todas].sort((a,b)=>compararFontes(a,b,serie));if(ordenadas.every((x,i)=>box.children[i]===x.botao))return;let foco=document.activeElement,rolagem=modal.scrollTop;for(let x of ordenadas)box.append(x.botao);if(todas.some(x=>x.botao===foco))foco.focus({preventScroll:true});modal.scrollTop=rolagem}
async function buscarSeeds(pagina,opcoes,box,todas,serie){let tentativas=0;while(modal.open&&box===document.querySelector('#opcoes')&&opcoes.some(x=>x.botao.isConnected)&&tentativas++<30){try{let r=await fetch('/api/seeds?url='+encodeURIComponent(pagina));if(!r.ok)throw Error();let dados=await r.json(),pending=false;for(let x of opcoes){let d=dados[x.item.hash]||{};if(d.formato_estado==='pronto'&&d.formato_video)x.item.formato_video=d.formato_video;x.seeds=d.estado==='pronto'&&Number.isFinite(d.seeds)?d.seeds:null;let label=descricao(x.item)+(x.existente?' · Já adicionado':'');if(d.formato_estado==='consultando'&&!x.item.formato_video){label=label.replace('Formato: não informado','Formato: consultando');pending=true}let seed=d.estado==='consultando'?'consultando':d.estado==='pronto'?(d.origem==='conectados'?'≥':'~')+d.seeds:'indisponível';if(d.estado==='consultando')pending=true;x.botao.textContent=label+' · Seeds: '+seed}ordenarFontesPorSeeds(box,todas,serie);if(!pending)return}catch(e){for(let x of opcoes)x.botao.textContent=descricao(x.item)+(x.existente?' · Já adicionado':'')+' · Seeds: indisponível';return}await new Promise(resolve=>setTimeout(resolve,3000))}for(let x of opcoes)if(x.botao.isConnected)x.botao.textContent=x.botao.textContent.replace('Formato: consultando','Formato: não informado').replace('Seeds: consultando','Seeds: indisponível')}
async function pedido(url,obj){let r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj)});let data=await r.json();if(!r.ok)throw Error(data.erro||'Erro');return data}
async function mostrarArquivos(item){document.querySelector('#modal-titulo').textContent='Arquivos — '+item.nome;let box=document.querySelector('#opcoes');box.replaceChildren();let aviso=document.createElement('p');aviso.textContent='Carregando arquivos...';box.append(aviso);modal.showModal();try{let dados=await pedido('/api/arquivos',{hash:item.hash});box.replaceChildren();if(!dados.arquivos.length){box.textContent='Nenhum arquivo encontrado.';return}for(let f of dados.arquivos){let linha=document.createElement('div');linha.className='arquivo';let texto=document.createElement('div');texto.textContent=f.nome+' · '+(f.tamanho/1048576).toFixed(1)+' MB';linha.append(texto);if(f.compactado){let botao=document.createElement('button');botao.className='opcao';botao.textContent='Descompactar em pasta com o nome do arquivo';botao.onclick=()=>extrair(item,f,botao);linha.append(botao)}box.append(linha)}}catch(e){aviso.textContent=e.message}}
async function extrair(item,f,botao){if(!confirm('Descompactar "'+f.nome+'" em uma pasta ao lado do arquivo?'))return;botao.disabled=true;try{await pedido('/api/extrair',{hash:item.hash,indice:f.indice});botao.textContent='Extraindo...';let timer=setInterval(async()=>{try{let res=await pedido('/api/extracao',{hash:item.hash,indice:f.indice});if(res.estado==='concluido'||res.estado==='erro'){clearInterval(timer);botao.textContent=res.estado==='concluido'?'Concluído':'Tentar novamente';botao.disabled=res.estado==='concluido';alert(res.mensagem)}}catch(e){clearInterval(timer);botao.disabled=false;botao.textContent='Tentar novamente';alert(e.message)}},2000)}catch(e){botao.disabled=false;alert(e.message)}}
async function carregarBiblioteca(){try{if(!itens.length){let catalogo=await fetch('/api/lista');if(!catalogo.ok)throw Error('Falha ao carregar dados do catálogo');let d=await catalogo.json();itens=d.itens;downloads=d.downloads;streams=d.streams||{};generosLista()}let r=await fetch('/api/biblioteca');if(!r.ok)throw Error(await r.text());biblioteca=await r.json();render()}catch(e){msg.textContent='Erro ao carregar vídeos: '+e.message}}
const playerModal=document.querySelector('#player-modal'),video=document.querySelector('#video');let atual=null,ultimoEnvio=0,hlsPlayer=null,sessaoTemp=null,tempReproduzindo=false,proximoTemp=null;
function finalizarTemp(beacon=false){if(!sessaoTemp)return;let sid=sessaoTemp;sessaoTemp=null;tempReproduzindo=false;let payload={sessao:sid};if(atual&&Number.isFinite(video.currentTime)&&Number.isFinite(video.duration)){payload.id=atual.id;payload.posicao=video.currentTime;payload.duracao=video.duration}let body=JSON.stringify(payload);if(beacon&&navigator.sendBeacon){navigator.sendBeacon('/api/assistir/parar',new Blob([body],{type:'application/json'}))}else fetch('/api/assistir/parar',{method:'POST',headers:{'Content-Type':'application/json'},body,keepalive:true}).catch(()=>{})}
modal.addEventListener('close',()=>{if(sessaoTemp&&!tempReproduzindo)finalizarTemp()});
window.addEventListener('pagehide',()=>finalizarTemp(true));
setInterval(()=>{if(sessaoTemp)pedido('/api/assistir/status',{sessao:sessaoTemp}).catch(()=>{})},30000);
let revisaoOffset=0,revisaoCategoria='zero';
document.querySelector('#revisar-seeds').onclick=()=>{revisaoCategoria='zero';mostrarRevisaoSeeds(0)};
async function mostrarRevisaoSeeds(offset){revisaoOffset=offset;document.querySelector('#modal-titulo').textContent='Revisar fontes de torrent';let box=document.querySelector('#opcoes');box.replaceChildren();let aviso=document.createElement('p');aviso.textContent='Pantufando 🐾';box.append(aviso);if(!modal.open)modal.showModal();try{let query=new URLSearchParams({offset:String(offset),categoria:revisaoCategoria});let r=await fetch('/api/revisao-seeds?'+query);let d=await r.json();if(!r.ok)throw Error(d.erro||'Falha ao carregar');aviso.textContent=revisaoCategoria==='disponibilidade'?d.total+' fonte(s) no qBittorrent com disponibilidade abaixo de 1,0. Este valor muda com os participantes conectados e não comprova que o torrent está morto. Torrents não acompanhados ou sem disponibilidade conhecida não aparecem aqui.':d.total+' fonte(s) nesta categoria. A consulta não consegue provar que um torrent está definitivamente morto: outros peers ou trackers podem ter partes disponíveis. Verificados nesta rodada: '+(d.estado.processados||0)+' / '+(d.estado.total||0)+'.';let filtros=document.createElement('div');filtros.className='acoes';for(let [id,nome] of [['zero','0 seeds nos trackers'],['sem_resposta','Sem resposta'],['disponibilidade','Disponibilidade abaixo de 1,0']]){let b=document.createElement('button');b.textContent=(revisaoCategoria===id?'✓ ':'')+nome;b.onclick=()=>{revisaoCategoria=id;mostrarRevisaoSeeds(0)};filtros.append(b)}box.append(filtros);if(!d.itens.length){let p=document.createElement('p');p.textContent=revisaoCategoria==='disponibilidade'?'Nenhuma fonte acompanhada pelo qBittorrent com disponibilidade conhecida abaixo de 1,0.':'Nenhuma fonte encontrada nesta página; os resultados são da última verificação salva.';box.append(p)}let selecoes=[];if(d.itens.length){let todos=document.createElement('button');todos.className='opcao';todos.textContent='Selecionar ou desmarcar todos desta página';todos.onclick=()=>{let checked=selecoes.some(x=>!x.checked);for(let x of selecoes)x.checked=checked};box.append(todos)}for(let x of d.itens){let row=document.createElement('label');row.className='arquivo';row.style.display='flex';row.style.alignItems='center';row.style.gap='10px';let check=document.createElement('input');check.type='checkbox';check.style.width='auto';check.value=x.id;selecoes.push(check);let text=document.createElement('span');let data=x.verificado?new Date(x.verificado*1000).toLocaleString('pt-BR'):'';let evid=x.categoria==='disponibilidade'?'Disponibilidade: '+x.disponibilidade.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:3}):x.categoria==='sem_resposta'?'Sem resposta dos trackers':('0 seeds · '+(x.leechers==null?'participantes não verificados':x.leechers+' participante(s) incompleto(s)')+' · '+x.zeros+' verificação(ões)');text.textContent=[x.nome,x.fonte,x.episodio,x.qualidade,x.tamanho,evid,x.categoria==='disponibilidade'?'':x.respostas+' tracker(s) responderam',data].filter(Boolean).join(' · ');row.append(check,text);box.append(row)}if(d.itens.length){let remove=document.createElement('button');remove.className='opcao';remove.textContent='Remover selecionados do catálogo';remove.onclick=async()=>{let ids=selecoes.filter(x=>x.checked).map(x=>x.value);if(!ids.length){alert('Selecione ao menos uma fonte.');return}if(!confirm('Remover '+ids.length+' fonte(s) selecionada(s) do catálogo? Downloads e arquivos salvos serão mantidos.'))return;remove.disabled=true;try{await pedido('/api/revisao-seeds/remover',{ids,categoria:revisaoCategoria});itens=[];if(aba==='catalogo'||aba==='favoritos')iniciarCatalogo();else if(aba==='continuar')mostrarContinuar();else if(aba==='downloads')atualizar();else if(aba==='biblioteca')carregarBiblioteca();mostrarRevisaoSeeds(revisaoOffset)}catch(e){remove.disabled=false;alert(e.message)}};box.append(remove)}if(offset>0){let prev=document.createElement('button');prev.className='opcao';prev.textContent='Página anterior';prev.onclick=()=>mostrarRevisaoSeeds(Math.max(0,offset-100));box.append(prev)}if(d.proximo!==null){let next=document.createElement('button');next.className='opcao';next.textContent='Próxima página';next.onclick=()=>mostrarRevisaoSeeds(d.proximo);box.append(next)}}catch(e){aviso.textContent='Não foi possível carregar: '+e.message}}

function tempoRestante(segundos){if(!Number.isFinite(segundos)||segundos<=0)return 'calculando';let minutos=Math.ceil(segundos/60);if(minutos<60)return minutos+' min';let horas=Math.floor(minutos/60),resto=minutos%60;return horas+' h'+(resto?' '+resto+' min':'')}
async function assistirAgora(item,experimental=false,retomar=false){if(sessaoTemp){alert('Encerre a reprodução anterior primeiro.');return}document.querySelector('#modal-titulo').textContent='Preparando para assistir';let box=document.querySelector('#opcoes');box.replaceChildren();let aviso=document.createElement('p');aviso.textContent=experimental?'Preparando para assistir...':'Baixando para assistir após 100%...';box.append(aviso);if(!modal.open)modal.showModal();try{let started=await pedido('/api/assistir/iniciar',{id:item.id,experimental,retomar,episodio_alvo:item.pacote_episodios?item.episodio_alvo:null});sessaoTemp=started.sessao;let sid=sessaoTemp;if(!modal.open){finalizarTemp();return}while(sessaoTemp===sid){let r=await pedido('/api/assistir/status',{sessao:sid});if(sessaoTemp!==sid)return;if(r.estado==='erro')throw Error(r.mensagem);if(r.estado==='pronto'&&r.videos.length){proximoTemp=r.proximo_episodio||null;if(r.videos.length===1){tempReproduzindo=true;reproduzir(r.videos[0])}else escolherVideos(r.videos);return}aviso.textContent='Preparando para assistir · '+Math.floor((r.progresso||0)*100)+'%'+(r.mensagem?' — '+r.mensagem:'')+(r.progresso<1?' · Tempo restante: '+tempoRestante(r.tempo_restante_segundos):'');await new Promise(resolve=>setTimeout(resolve,3000))}}catch(e){if(sessaoTemp)finalizarTemp();aviso.textContent='Não foi possível assistir: '+e.message}}

function salvarPosicao(){if(!atual||!Number.isFinite(video.duration)||!Number.isFinite(video.currentTime))return;fetch('/api/progresso',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:atual.id,posicao:video.currentTime,duracao:video.duration,sessao:sessaoTemp}),keepalive:true}).catch(()=>{})}
video.addEventListener('timeupdate',()=>{if(Date.now()-ultimoEnvio>10000){ultimoEnvio=Date.now();salvarPosicao()}});video.addEventListener('pause',salvarPosicao);video.addEventListener('ended',async()=>{salvarPosicao();if(!sessaoTemp||!proximoTemp)return;let sid=sessaoTemp;let progressoAnterior={id:atual.id,posicao:video.currentTime,duracao:video.duration};proximoTemp=null;video.pause();if(hlsPlayer){hlsPlayer.destroy();hlsPlayer=null}video.removeAttribute('src');video.load();playerModal.close();document.querySelector('#modal-titulo').textContent='Preparando próximo episódio';let box=document.querySelector('#opcoes');box.replaceChildren();let aviso=document.createElement('p');aviso.textContent='Pantufando 🐾';box.append(aviso);if(!modal.open)modal.showModal();try{await pedido('/api/assistir/proximo',{sessao:sid,...progressoAnterior});while(sessaoTemp===sid){let r=await pedido('/api/assistir/status',{sessao:sid});if(r.estado==='erro')throw Error(r.mensagem);if(r.estado==='pronto'&&r.videos.length){proximoTemp=r.proximo_episodio||null;reproduzir(r.videos[0]);return}aviso.textContent=r.mensagem||'Pantufando 🐾';await new Promise(resolve=>setTimeout(resolve,3000))}}catch(e){aviso.textContent='Não foi possível preparar o próximo episódio: '+e.message}});window.addEventListener('pagehide',salvarPosicao);
document.querySelector('#player-inicio').onclick=()=>{if(!atual)return;try{video.currentTime=0;video.play().catch(()=>{})}catch(e){document.querySelector('#player-info').textContent='O início ainda não está disponível.'}};
document.querySelector('#player-fechar').onclick=()=>{salvarPosicao();finalizarTemp();video.pause();if(hlsPlayer){hlsPlayer.destroy();hlsPlayer=null}video.removeAttribute('src');video.load();playerModal.close();if(aba==='biblioteca')carregarBiblioteca();carregarContinuar()};
function contextoLegenda(x,ep){return {pagina:x.pagina,nome:x.nome||x.titulo||'',arquivo:x.arquivo||'',versao:x.versao||'',episodio_texto:x.episodio||'',temporada:ep?ep.temporada:0,episodio:ep?ep.numero:0}}
async function buscarLegendas(item,ep){let ctx=contextoLegenda(item,ep);document.querySelector('#modal-titulo').textContent='Buscar legenda PT-BR';let box=document.querySelector('#opcoes');box.replaceChildren();texto('p','Buscando legendas...',box);if(!modal.open)modal.showModal();try{let data=await pedido('/api/legendas/buscar',ctx);box.replaceChildren();if(!data.length){texto('p','Nenhuma legenda encontrada.',box);return}for(let x of data){let b=document.createElement('button');b.className='opcao';b.textContent=x.nome+(x.autor?' · '+x.autor:'');b.onclick=async()=>{b.disabled=true;try{await pedido('/api/legendas/baixar',{...ctx,id:x.id});b.textContent='✓ Legenda salva no servidor'}catch(e){b.disabled=false;alert(e.message)}};box.append(b)}}catch(e){box.textContent='Não foi possível buscar: '+e.message}}
const legendaSelecionada=document.querySelector('#legenda-selecionada'),legendaAjuste=document.querySelector('#legenda-ajuste');
function aplicarLegenda(){video.querySelectorAll('track').forEach(t=>t.remove());if(!legendaSelecionada.value)return;let t=document.createElement('track');t.kind='subtitles';t.label='Português (Brasil)';t.srclang='pt-BR';t.src='/legendas/'+legendaSelecionada.value+'.vtt?ajuste='+encodeURIComponent(legendaAjuste.value||0);t.default=true;video.append(t);t.addEventListener('load',()=>{t.track.mode='showing'})}
legendaSelecionada.onchange=aplicarLegenda;legendaAjuste.onchange=aplicarLegenda;
async function carregarLegendas(x){legendaSelecionada.replaceChildren(new Option('Sem legenda',''));legendaAjuste.value=0;try{let data=await pedido('/api/legendas/listar',contextoLegenda(x));for(let l of data)legendaSelecionada.add(new Option(l.nome,l.id))}catch(e){document.querySelector('#player-info').textContent='Não foi possível carregar legendas: '+e.message}}
async function reproduzir(x,tocar=false){
    await carregarLegendas(x);
    if(modal.open)modal.close();
    atual=x;
    document.querySelector('#player-titulo').textContent=x.titulo+(x.episodio?' — '+x.episodio:'');
    let info=document.querySelector('#player-info');
    info.textContent='Toque em play para assistir ao arquivo original.';
    if(hlsPlayer){hlsPlayer.destroy();hlsPlayer=null}
    video.removeAttribute('src');
    const posicaoSalva=Number(x.historico?.posicao);
    const inicio=Number.isFinite(posicaoSalva)&&posicaoSalva>3?posicaoSalva:0;
    const autoPlay=x.temporario||tocar;
    const iniciarPlayer=()=>{
        if(atual!==x||!autoPlay)return;
        video.play().then(()=>{info.textContent='Reprodução temporária em andamento.'})
                    .catch(()=>{info.textContent='Toque em play para começar a assistir.'});
    };
    video.onloadedmetadata=()=>{
        video.onseeked=null;
        const intervalo=video.seekable;
        const inicioDisponivel=intervalo.length&&inicio>=intervalo.start(0)&&inicio<=intervalo.end(intervalo.length-1);
        if((x.hls&&(hlsPlayer||inicioDisponivel))||(!x.hls&&inicio>0&&inicio<video.duration-10)){
            try{video.currentTime=inicio}catch(e){}
        }
        if(video.seeking&&autoPlay){
            video.onseeked=()=>{video.onseeked=null;iniciarPlayer()};
        }else iniciarPlayer();
    };
    video.onerror=()=>{info.textContent='Este navegador não conseguiu reproduzir o arquivo. Você pode escolher Converter para MP4 na biblioteca.'};
    if(x.hls){
        const manifest=new URL(x.url,location.href);
        manifest.searchParams.set('inicio',String(inicio));
        const suportaHlsNativo=video.canPlayType('application/vnd.apple.mpegurl');
        if(window.Hls&&Hls.isSupported()&&(!suportaHlsNativo||window.MediaSource)){
            hlsPlayer=new Hls({startPosition:inicio,preferManagedMediaSource:!suportaHlsNativo});
            hlsPlayer.loadSource(manifest.href);
            hlsPlayer.attachMedia(video);
        }else if(suportaHlsNativo)video.src=manifest.href;
        else info.textContent='Este navegador não suporta a reprodução durante o download.';
    }else video.src='/video/'+x.id;
    playerModal.showModal();
    if(!hlsPlayer)video.load();
}
async function converterVideo(x,botao){if(!confirm('Converter "'+x.arquivo+'" para MP4 e apagar o original após verificar o resultado? O torrent será pausado e poderá precisar baixar o arquivo novamente se for retomado. Legendas e outras faixas que o MP4 não suporta não serão preservadas.'))return;botao.disabled=true;try{let resultado=await pedido('/api/converter',{id:x.id});botao.textContent='Convertendo e verificando...';let timer=setInterval(async()=>{try{let s=await pedido('/api/conversao',{id:x.id});if(s.estado==='pronto'||s.estado==='erro'){clearInterval(timer);alert(s.mensagem);if(s.estado==='pronto'){if(modal.open)modal.close();await carregarBiblioteca()}else{botao.disabled=false;botao.textContent='Converter para MP4'}}}catch(e){clearInterval(timer);botao.disabled=false;botao.textContent='Converter para MP4';alert(e.message)}},3000)}catch(e){botao.disabled=false;alert(e.message)}}

function escolherVideos(videos){document.querySelector('#modal-titulo').textContent='Escolha um vídeo ou episódio';let box=document.querySelector('#opcoes');box.replaceChildren();for(let x of videos){let linha=document.createElement('div');linha.className='arquivo';let b=document.createElement('button');b.className='opcao';let h=x.historico;b.textContent='▶ '+(x.episodio||x.arquivo)+(h?' · assistido '+Math.floor(h.posicao/60)+' min':'');b.onclick=()=>{if(sessaoTemp)tempReproduzindo=true;reproduzir(x)};let converter=document.createElement('button');converter.className='opcao';converter.textContent='Converter para MP4';converter.onclick=()=>converterVideo(x,converter);linha.append(b);if(x.direto&&h&&h.posicao>3){let inicio=document.createElement('button');inicio.className='opcao';inicio.textContent='Começar do zero';inicio.onclick=()=>{if(sessaoTemp)tempReproduzindo=true;reproduzir({...x,historico:null})};linha.append(inicio)}if(!x.direto)linha.append(converter);box.append(linha)}if(!modal.open)modal.showModal()}

function renderBiblioteca(termo){let porPagina=new Map(itens.map(x=>[x.pagina,x]));let genero=document.querySelector('#genero').value;for(let x of biblioteca){let dados=porPagina.get(x.pagina);if(dados)Object.assign(x,{nota:dados.nota,data:dados.data,genero_ids:dados.genero_ids,anime:dados.anime})}let filtrados=biblioteca.filter(x=>x.titulo.toLocaleLowerCase().includes(termo)&&(!genero||(genero==='anime'?x.anime:!x.anime&&(x.genero_ids||[]).some(id=>String(id)===genero))));let groups=new Map();for(let x of filtrados){let k=x.pagina;if(!groups.has(k))groups.set(k,[]);groups.get(k).push(x)}let ordenados=ordenarGrupos([...groups.values()]);document.querySelector('#total').textContent=ordenados.length+' títulos prontos para assistir';for(let xs of ordenados){let x=xs[0];let card=document.createElement('div');card.className='card';let art=document.createElement('div');art.className='art';if(x.imagem){let img=document.createElement('img');img.src=x.imagem;img.loading='lazy';img.alt='';img.onerror=()=>{img.remove();art.textContent='▶'};art.append(img)}else art.textContent='▶';let body=document.createElement('div');body.className='content';let name=document.createElement('div');name.className='name';name.textContent=x.titulo;let stat=document.createElement('div');stat.className='status';let recentes=xs.filter(v=>v.historico).sort((a,b)=>b.historico.atualizado-a.historico.atualizado);stat.textContent=recentes.length?'Último assistido: '+(recentes[0].episodio||recentes[0].arquivo):xs.length+' vídeo(s) disponível(is)';let b=document.createElement('button');b.textContent='Assistir';b.onclick=()=>escolherVideos(xs);let detalhe=document.createElement('button');detalhe.textContent='Detalhes e elenco';detalhe.onclick=()=>detalhes(x);body.append(name,stat,b,detalhe);card.append(art,body);lista.append(card)}}
function render(){
 if(aba==='manuais')return;
 if(aba==='continuar'){mostrarContinuar();return}
 if(aba==='catalogo'||aba==='favoritos'){iniciarCatalogo();return}let termo=document.querySelector('#busca').value.toLocaleLowerCase();lista.replaceChildren();if(aba==='biblioteca'){renderBiblioteca(termo);return}let fontesPorTitulo=new Map();for(const x of itens){let k=x.nome.trim().toLocaleLowerCase();if(!fontesPorTitulo.has(k))fontesPorTitulo.set(k,new Set());fontesPorTitulo.get(k).add(x.fonte)}
 let genero=document.querySelector('#genero').value;let filtrados=itens.filter(x=>x.nome.toLocaleLowerCase().includes(termo)&&(!genero||(genero==='anime'?x.anime:!x.anime&&(x.genero_ids||[]).some(id=>String(id)===genero))));let grupos=[];
 if(aba==='downloads'){let vistos=new Set();for(let x of filtrados){if(x.hash&&downloads[x.hash]&&!vistos.has(x.hash)){vistos.add(x.hash);grupos.push([x])}}}
 else{let porPagina=new Map();for(let x of filtrados){let chave=x.pagina||x.nome;if(!porPagina.has(chave))porPagina.set(chave,[]);porPagina.get(chave).push(x)}grupos=[...porPagina.values()]}
 ordenarGrupos(grupos);
 document.querySelector('#total').textContent=grupos.length+(aba==='downloads'?' downloads':' títulos encontrados');
 for(let variantes of grupos){let item=variantes[0],t=downloads[item.hash],card=document.createElement('div');card.className='card';let art=document.createElement('div');art.className='art';if(item.imagem){let img=document.createElement('img');img.src=item.imagem;img.loading='lazy';img.alt='';img.onerror=()=>{img.remove();art.textContent='▶'};art.append(img)}else art.textContent='▶';let body=document.createElement('div');body.className='content';let name=document.createElement('div');name.className='name';let repetido=fontesPorTitulo.get(item.nome.trim().toLocaleLowerCase()).size>1;name.textContent=item.nome+(repetido?' ('+item.fonte+')':'');body.append(name);
 let status=document.createElement('div');status.className='status';
 if(aba==='downloads'&&t){status.textContent=estado(t)+' · '+Math.floor(t.progress*100)+'%'+(t.erro?' · '+t.erro:'');body.append(status);let info=document.createElement('small');info.textContent=descricao(item);body.append(info);let p=document.createElement('progress');p.max=1;p.value=t.progress;body.append(p);let grupo=document.createElement('div');grupo.className='acoes';let pausado=(t.state||'').startsWith('stopped')||(t.state||'').startsWith('paused');let b=document.createElement('button');b.textContent=pausado?'Continuar':'Pausar';b.onclick=()=>acao(item,pausado?'continuar':'pausar',b);let del=document.createElement('button');del.className='excluir';del.textContent='Excluir';del.onclick=()=>acao(item,'excluir',del);grupo.append(b,del);body.append(grupo);if(t.progress>=1&&!item.direto){let arquivos=document.createElement('button');arquivos.textContent='Ver arquivos';arquivos.onclick=()=>mostrarArquivos(item);body.append(arquivos)}}
 else{let num=variantes.filter(v=>!!downloads[v.hash]).length;status.textContent=num?num+' versão(ões) adicionada(s)':variantes.length+' versão(ões) disponível(is)';body.append(status);let b=document.createElement('button');b.textContent='Baixar no PC';if(!item.animefire_titulo&&variantes.length===1&&downloads[item.hash]){b.textContent='Já adicionado';b.disabled=true}else b.onclick=()=>item.animefire_titulo?escolherAnimeFire(item):escolher(variantes);body.append(b);let assistir=document.createElement('button');assistir.textContent='Assistir';assistir.onclick=()=>item.animefire_titulo?escolherAnimeFire(item,'assistir'):escolher(variantes,'assistir');body.append(assistir);let detalhe=document.createElement('button');detalhe.textContent='Detalhes e elenco';detalhe.onclick=()=>detalhes(item);body.append(detalhe);let revisar=document.createElement('button');revisar.textContent='Atualizar este título';revisar.onclick=()=>revisarTitulo(item,revisar);body.append(revisar)}card.append(art,body);lista.append(card)}
}
let geracaoCatalogo=0,proximoCatalogo=0,carregandoCatalogo=false,controladorCatalogo=null,tempoBusca=null;
const paginasExibidas=new Set();
const sentinela=document.querySelector('#sentinela-catalogo'),estadoCarga=document.querySelector('#estado-carregamento'),botaoMais=document.querySelector('#carregar-mais');
function mostrarGeneros(generos){let sel=document.querySelector('#genero'),old=sel.value;let opts=Object.entries(generos).sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));sel.replaceChildren(new Option('Todos',''));for(let [id,nome] of opts)sel.add(new Option(nome,id));sel.add(new Option('Adam Driver','adam_driver'));sel.value=old}
function cardCatalogo(grupo){let item=grupo.versoes[0],card=document.createElement('div');card.className='card catalogo-card';card.tabIndex=0;card.setAttribute('role','button');card.setAttribute('aria-label','Abrir '+item.nome);let art=document.createElement('div');art.className='art';if(item.imagem){let img=document.createElement('img');img.src=item.imagem;img.loading='lazy';img.alt='';img.onerror=()=>{img.remove();art.textContent='▶'};art.append(img)}else art.textContent='▶';let body=document.createElement('div');body.className='content';let name=document.createElement('div');name.className='name';name.textContent=item.nome.replace(/\s*\((?:19|20)\d{2}\)\s*$/,'')+(grupo.repetido?' ('+item.fonte+')':'');body.append(name);card.append(art,body);card.onclick=()=>abrirFicha(item);card.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();abrirFicha(item)}};return card}

let fichaAtual=null;
function botaoAcao(label,fn,container){let b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=fn;container.append(b);return b}
function texto(tag,valor,container,classe=''){let el=document.createElement(tag);el.textContent=valor;if(classe)el.className=classe;container.append(el);return el}
function posicao(h){if(!h)return 'Ainda não assistido';let m=Math.floor((h.posicao||0)/60),d=Math.floor((h.duracao||0)/60);return (h.duracao&&h.posicao/h.duracao>=.9?'Assistido':'Parou em '+m+' min')+(d?' / '+d+' min':'')}
async function carregarContinuar(){try{let r=await fetch('/api/catalogo-web?'+new URLSearchParams({favoritos:'1',saga:document.querySelector('#saga').value}));if(!r.ok)return;let data=await r.json(),area=document.querySelector('#continuar-area'),box=document.querySelector('#continuar-cards');box.replaceChildren();for(let card of data.cards)box.append(cardCatalogo(card));area.hidden=aba!=='catalogo'||!data.cards.length||!document.querySelector('#ficha-pagina').hidden}catch(e){}}

function escolherOuExecutar(versions,modo,retomar=false){if(!versions.length){alert('Nenhuma fonte identificada para este episódio.');return}escolher(versions,modo,retomar)}
async function abrirFicha(item){
    document.body.classList.add('ficha-aberta');
    let page=document.querySelector('#ficha-pagina');
    fichaAtual=item;
    document.querySelector('#catalogo-area').hidden=true;
    document.querySelector('#continuar-area').hidden=true;
    page.hidden=false;
    page.replaceChildren();
    botaoAcao('← Voltar',voltarFicha,page).className='ficha-voltar';
    texto('p','Pantufando 🐾',page);
    window.scrollTo({top:0});
    try{await recarregarFicha(item)}
    catch(e){if(fichaAtual===item)texto('p',e.message,page)}
}
async function mostrarContinuar(){lista.replaceChildren();document.querySelector('#total').textContent='Pantufando 🐾';try{let r=await fetch('/api/continuar?'+new URLSearchParams({genero:document.querySelector('#genero').value,tipo:document.querySelector('#tipo').value,streaming:document.querySelector('#streaming').value,saga:document.querySelector('#saga').value}));if(!r.ok)throw Error('Não foi possível carregar a lista');let data=await r.json();if(aba!=='continuar')return;document.querySelector('#total').textContent=data.length+' títulos em andamento';for(let v of data){let x={nome:v.titulo.replace(/\s*\((?:19|20)\d{2}\)\s*$/,''),pagina:v.pagina,fonte:v.fonte,imagem:v.imagem};let card=cardCatalogo({versoes:[x],repetido:false});texto('small',(v.episodio||'')+' · '+posicao(v.historico),card.querySelector('.content'));let btn=document.createElement('button');btn.textContent='Remover da lista';btn.onclick=async e=>{e.stopPropagation();btn.disabled=true;try{await pedido('/api/continuar/remover',{pagina:v.pagina});await mostrarContinuar()}catch(err){btn.disabled=false;alert(err.message)}};card.querySelector('.content').append(btn);lista.append(card)}}catch(e){msg.textContent=e.message}}
function voltarFicha(){document.body.classList.remove('ficha-aberta');fichaAtual=null;document.querySelector('#ficha-pagina').hidden=true;document.querySelector('#catalogo-area').hidden=false;if(aba==='favoritos'){iniciarCatalogo();return}if(aba==='continuar'){mostrarContinuar();return}carregarContinuar();if(sentinela.getBoundingClientRect().top<innerHeight+500)carregarPaginaCatalogo()}
async function definirFavorito(item,ativo,botao){botao.disabled=true;try{await pedido('/api/favoritos',{pagina:item.pagina,ativo});await recarregarFicha(item);if(fichaAtual===item)document.querySelector('.ficha-favorito')?.focus()}catch(e){botao.disabled=false;alert(e.message)}}
function menuFicha(actions){
    let menu=document.createElement('details');
    menu.className='ficha-menu';
    texto('summary','Mais opções',menu);
    let opcoes=document.createElement('div');
    opcoes.className='ficha-menu-lista';
    menu.append(opcoes);
    actions.append(menu);
    return opcoes;
}
function acoesDeReproducao(actions,opcoes,versions,videos,historico,alvo=null,fontesIniciais=null){
    const episodeKey=alvo||chaveHistorico(historico);
    const original=historico?versions.filter(v=>historico.hash&&v.hash===historico.hash):[];
    const episodios=episodeKey?versions.filter(v=>v.temporada===episodeKey[0]&&v.numero===episodeKey[1]):[];
    const paraStreaming=vv=>vv.map(v=>v.pacote_episodios&&episodeKey&&(!v.temporada||v.temporada===episodeKey[0])?{...v,episodio_alvo:episodeKey}:v);
    const paraContinuar=original.length?original:episodios;
    const baixado=(historico&&videos.find(v=>v.id===historico.id))||videos[0];
    const continuar=historico?.historico?.posicao>3;
    if(baixado){
        botaoAcao(continuar?'Continuar':'Assistir',()=>{
            reproduzir({...baixado,historico:continuar?historico.historico:null},true);
        },actions).className='ficha-play';
    }else if(versions.length){
        const retomar=Boolean(continuar&&paraContinuar.length);
        const sources=retomar?paraContinuar:(fontesIniciais??versions);
        botaoAcao(retomar?'Continuar':'Assistir',()=>escolherOuExecutar(paraStreaming(sources),'streaming',retomar),actions).className='ficha-play';
    }
    if(versions.length){
        if(baixado||fontesIniciais||continuar&&paraContinuar.length)botaoAcao('Ver todas as fontes',()=>escolherOuExecutar(paraStreaming(versions),'streaming'),opcoes);
        if(!baixado&&continuar&&paraContinuar.length&&historico.historico.modo_reproducao==='assistir'){
            botaoAcao('Continuar no modo anterior',()=>escolherOuExecutar(paraContinuar,'assistir',true),opcoes);
        }
        botaoAcao('Assistir após baixar 100%',()=>escolherOuExecutar(versions,'assistir'),opcoes);
        botaoAcao('Baixar no PC',()=>escolherOuExecutar(versions,'baixar'),opcoes);
    }
    if(baixado&&continuar)botaoAcao('Começar do zero',()=>reproduzir({...baixado,historico:null},true),opcoes);
    if(videos.length)botaoAcao('Vídeos baixados e conversão',()=>escolherVideos(videos),opcoes);
}
async function recarregarFicha(item,mensagem=''){
    const r=await fetch('/api/roku/ficha?url='+encodeURIComponent(item.pagina));
    if(!r.ok)throw Error('Não foi possível carregar a ficha');
    const dados=await r.json();
    if(fichaAtual===item)renderFicha(dados,item,mensagem);
}
function renderFicha(d,item,mensagem=''){
    const page=document.querySelector('#ficha-pagina');
    const abertas=new Set([...page.querySelectorAll('details[data-temporada][open]')].map(sec=>sec.dataset.temporada));
    page.replaceChildren();
    botaoAcao('← Voltar',voltarFicha,page).className='ficha-voltar';
    const info=d.metadata||{}, videos=d.videos||[], versions=d.versoes||[], hist=(d.historico||[])[0];
    const episodios=d.episodios_ficha||[], isSerie=d.tipo_obra==='tv'||(d.tipo_obra!=='movie'&&(info.tipo==='tv'||episodios.length>0));
    const temporadas=isSerie?[...new Set([...(d.temporadas||[]),...episodios.map(e=>e.temporada)])].sort((a,b)=>a-b):[];
    const ativos=versions.filter(v=>v.download);
    const panel=document.createElement('div');
    panel.className='ficha-painel';
    const img=info.imagem_fundo||info.imagem||item.imagem;
    if(img){
        const arte=document.createElement('img');
        arte.className='ficha-arte'+(info.imagem_fundo?'':' ficha-arte-retrato');
        arte.src=img;arte.alt='';arte.decoding='async';panel.append(arte);
    }
    const box=document.createElement('div');
    box.className='ficha-texto';
    const identidade=document.createElement('div');
    identidade.className='ficha-identidade';
    texto('p',isSerie?'SÉRIE':'FILME',identidade,'ficha-tipo');
    texto('h1',item.nome.replace(/\s*\((?:19|20)\d{2}\)\s*$/,''),identidade);
    texto('p',[info.nota!=null?'IMDb ★ '+Number(info.nota).toFixed(1):'',info.data||'',info.duracao?info.duracao+' min':'',(info.generos||[]).join(', ')].filter(Boolean).join(' · '),identidade,'ficha-meta');
    const resumo=document.createElement('div');
    resumo.className='ficha-resumo';
    texto('p',info.sinopse||(info.estado==='pendente'?'Pantufando 🐾':'Sinopse indisponível.'),resumo);
    const status=videos.length?'Vídeo disponível no PC':ativos.length?ativos.slice(0,2).map(v=>estado(v.download)+' · '+Math.floor((v.download.progress||0)*100)+'%').join(' | '):'Ainda não baixado';
    texto('p',[hist&&[hist.episodio,posicao(hist.historico)].filter(Boolean).join(' · '),status].filter(Boolean).join('  |  '),resumo,'ficha-estado');
    const actions=document.createElement('div');
    actions.className='ficha-acoes';
    const opcoes=menuFicha(actions),menu=opcoes.parentElement;
    const temProgresso=hist?.historico?.posicao>3;
    const alvo=temProgresso?chaveHistorico(hist):isSerie?[1,1]:null;
    const epAtual=isSerie?episodios.find(ep=>(temProgresso&&ep.historico?.atualizado===hist.historico?.atualizado)||(ep.temporada===alvo?.[0]&&ep.numero===alvo?.[1])):null;
    const videosAlvo=isSerie?epAtual?.videos||videos.filter(v=>temProgresso&&v.id===hist.id):videos;
    const fontesIniciais=isSerie?epAtual?.versoes?.length?epAtual.versoes:versions.filter(v=>{
        const [t,e]=chaveFonteSerie(v);
        return t===alvo?.[0]&&(e===alvo?.[1]||v.pacote_episodios);
    }):null;
    acoesDeReproducao(actions,opcoes,versions,videosAlvo,hist,alvo,fontesIniciais);
    if(videosAlvo.length!==videos.length&&videos.length)botaoAcao('Todos os vídeos baixados',()=>escolherVideos(videos),opcoes);
    if(temporadas.length)botaoAcao('Temporadas',()=>page.querySelector('.ficha-temporadas').scrollIntoView({block:'start'}),actions);
    const favorito=botaoAcao(d.favorito?'★':'☆',e=>definirFavorito(item,!d.favorito,e.currentTarget),actions);
    const legendaFavorito=d.favorito?'Remover dos favoritos':'Adicionar aos favoritos';
    favorito.className='ficha-favorito';favorito.title=legendaFavorito;
    favorito.setAttribute('aria-label',legendaFavorito);favorito.setAttribute('aria-pressed',String(!!d.favorito));
    actions.append(menu);
    const aviso=texto('p',mensagem,resumo,'ficha-atualizacao');
    aviso.setAttribute('role','status');
    if(!d.somente_metadados)botaoAcao('Buscar legendas PT-BR',()=>buscarLegendas(item),opcoes);
    if(info.elenco?.length)botaoAcao('Ver elenco e detalhes',()=>detalhes(item),opcoes);
    botaoAcao('Recarregar informações e status',async e=>{
        let botao=e.currentTarget;botao.disabled=true;
        try{await recarregarFicha(item,'Informações e status recarregados.')}
        catch(erro){aviso.textContent=erro.message;botao.disabled=false}
    },opcoes);
    const apenasDrive=versions.length&&versions.every(v=>v.manual_drive);
    if(!d.somente_metadados&&!apenasDrive)botaoAcao(isSerie?'Buscar novos episódios e fontes':'Buscar novas fontes',e=>revisarTitulo(item,e.currentTarget,aviso),opcoes);
    box.append(identidade,resumo);panel.append(box);
    const barra=document.createElement('div');
    barra.className='ficha-barra-acoes';
    barra.append(actions);page.append(panel,barra);

    if(temporadas.length){
        const area=document.createElement('section');area.className='ficha-temporadas';
        texto('h2','Temporadas',area);
        for(const n of temporadas){
            const sec=document.createElement('details');sec.className='arquivo';sec.dataset.temporada=n;sec.open=abertas.has(String(n));
            texto('summary','Temporada '+n,sec);
            const pacotes=versions.filter(v=>v.temporada===n&&!v.numero&&!v.episodio);
            if(pacotes.length){
                const controls=document.createElement('div');controls.className='ficha-acoes';
                const op=menuFicha(controls);
                botaoAcao('Assistir temporada',()=>escolherOuExecutar(pacotes,'streaming'),controls).className='ficha-play';
                botaoAcao('Assistir temporada após 100%',()=>escolherOuExecutar(pacotes,'assistir'),op);
                botaoAcao('Baixar temporada no PC',()=>escolherOuExecutar(pacotes,'baixar'),op);
                controls.append(op.parentElement);sec.append(controls);
            }
            const grid=document.createElement('div');grid.className='ficha-episodios';
            for(const ep of episodios.filter(e=>e.temporada===n)){
                const row=document.createElement('article');row.className='ficha-episodio';
                if(ep.imagem){
                    const image=document.createElement('img');image.src=ep.imagem;image.loading='lazy';image.alt='';row.append(image);
                }
                const content=document.createElement('div');content.className='ficha-episodio-conteudo';
                texto('strong','Episódio '+ep.numero+(ep.nome?' — '+ep.nome:''),content);
                if(ep.sinopse)texto('p',ep.sinopse,content);
                const ev=ep.videos||[],es=ep.versoes||[],download=es.find(v=>v.download)?.download;
                texto('p',(ev.length?'Baixado':download?estado(download)+' · '+Math.floor(download.progress*100)+'%':'Não baixado')+' · '+posicao(ep.historico),content,'status-progresso');
                const controls=document.createElement('div');controls.className='ficha-acoes';
                const op=menuFicha(controls);
                const anterior=(d.historico||[]).find(h=>h.historico?.atualizado===ep.historico?.atualizado);
                acoesDeReproducao(controls,op,es,ev,anterior||{historico:ep.historico},[ep.temporada,ep.numero]);
                if(!d.somente_metadados)botaoAcao('Buscar legendas PT-BR',()=>buscarLegendas(item,ep),op);
                if(op.children.length)controls.append(op.parentElement);else op.parentElement.remove();
                content.append(controls);row.append(content);grid.append(row);
            }
            sec.append(grid);area.append(sec);
        }
        page.append(area);
    }
    if(ativos.length){
        const sec=document.createElement('details');sec.className='arquivo';
        texto('summary','Gerenciar downloads ativos ('+ativos.length+')',sec);
        for(const v of ativos){
            const line=document.createElement('div');line.className='arquivo';
            texto('p',descricao(v)+' · '+estado(v.download)+' '+Math.floor(v.download.progress*100)+'%',line);
            const controls=document.createElement('div');controls.className='acoes';
            const paused=/^(paused|stopped)/.test(v.download.state||'');
            botaoAcao(paused?'Retomar download':'Pausar download',e=>acao(v,paused?'continuar':'pausar',e.currentTarget),controls);
            botaoAcao('Excluir download',e=>acao(v,'excluir',e.currentTarget),controls);
            if(v.download.progress>=1&&!v.direto)botaoAcao('Ver ou extrair arquivos',()=>mostrarArquivos(v),controls);
            line.append(controls);sec.append(line);
        }
        page.append(sec);
    }
}
function chaveHistorico(h){
    const m=((h?.episodio||'')+' '+(h?.arquivo||'')).match(/(?:S|T)(\d+)[ ._-]*E(\d+)/i);
    return m?[Number(m[1]),Number(m[2])]:null;
}
function iniciarCatalogo(){if(aba!=='catalogo'&&aba!=='favoritos')return;document.body.classList.remove('ficha-aberta');fichaAtual=null;document.querySelector('#ficha-pagina').hidden=true;document.querySelector('#catalogo-area').hidden=false;paginasExibidas.clear();geracaoCatalogo++;if(controladorCatalogo)controladorCatalogo.abort();controladorCatalogo=new AbortController();proximoCatalogo=0;carregandoCatalogo=false;lista.replaceChildren();botaoMais.hidden=true;estadoCarga.textContent='';document.querySelector('#total').textContent='Pantufando 🐾';carregarPaginaCatalogo()}
async function carregarPaginaCatalogo(){if((aba!=='catalogo'&&aba!=='favoritos')||!document.querySelector('#ficha-pagina').hidden||carregandoCatalogo||proximoCatalogo===null)return;let geracao=geracaoCatalogo,offset=proximoCatalogo;carregandoCatalogo=true;botaoMais.hidden=true;estadoCarga.textContent='Pantufando 🐾';try{let params=new URLSearchParams({offset:String(offset),busca:document.querySelector('#busca').value,ordem:document.querySelector('#ordenar').value,genero:document.querySelector('#genero').value,tipo:document.querySelector('#tipo').value,streaming:document.querySelector('#streaming').value,saga:document.querySelector('#saga').value,favoritos:aba==='favoritos'?'1':'0'});let r=await fetch('/api/catalogo-web?'+params,{signal:controladorCatalogo.signal});let d=await r.json();if(!r.ok)throw Error(d.erro||'Falha ao carregar títulos');if(geracao!==geracaoCatalogo||(aba!=='catalogo'&&aba!=='favoritos'))return;proximoCatalogo=d.proximo;if(offset===0)mostrarGeneros(d.generos);let frag=document.createDocumentFragment();for(let card of d.cards){let pagina=card.versoes[0].pagina;if(paginasExibidas.has(pagina))continue;paginasExibidas.add(pagina);frag.append(cardCatalogo(card))}lista.append(frag);document.querySelector('#total').textContent=d.total+' títulos encontrados';estadoCarga.textContent=proximoCatalogo===null?(aba==='favoritos'&&d.total===0?'Nenhum favorito encontrado.':'Fim do catálogo'):'';botaoMais.hidden=proximoCatalogo===null;msg.textContent='';if(d.streaming_carregando){estadoCarga.textContent='Buscando produções originais no TMDB; os resultados são parciais.';if(offset===0&&d.total===0)setTimeout(()=>{if(geracao===geracaoCatalogo)iniciarCatalogo()},8000)}else if(d.streaming_erro)estadoCarga.textContent='Não foi possível atualizar os originais; resultados salvos podem estar incompletos.'}catch(e){if(e.name!=='AbortError'&&geracao===geracaoCatalogo){estadoCarga.textContent='Não foi possível carregar mais títulos: '+e.message;botaoMais.hidden=false;botaoMais.textContent='Tentar novamente'}}finally{if(geracao===geracaoCatalogo){carregandoCatalogo=false;if(proximoCatalogo!==null&&sentinela.getBoundingClientRect().top<innerHeight+500&&!estadoCarga.textContent.startsWith('Não foi'))setTimeout(carregarPaginaCatalogo,0)}}}
const observadorCatalogo=new IntersectionObserver(es=>{if(es.some(e=>e.isIntersecting))carregarPaginaCatalogo()},{rootMargin:'500px'});observadorCatalogo.observe(sentinela);botaoMais.onclick=carregarPaginaCatalogo;
const filtrosDisponiveis=[['ordenar','Ordem','nome'],['tipo','Tipo',''],['genero','Gênero',''],['streaming','Streaming',''],['saga','Saga','']];
const sagaModal=document.querySelector('#saga-modal');
const sagaSelect=document.querySelector('#saga');
const sagaBotao=document.querySelector('#saga-abrir');
const sagaCards=document.querySelector('#saga-cards');
function selecionarSaga(id){
    sagaSelect.value=id;
    sagaModal.close();
    aplicarFiltros();
    sagaBotao.focus();
}
async function abrirSagas(){
    if(sagaModal.open)return;
    sagaModal.showModal();
    if(sagaSelect.options.length===1){
        sagaCards.textContent='Pantufando 🐾';
        try{
            const r=await fetch('/api/sagas');
            if(!r.ok)throw Error();
            const sagas=await r.json();
            const cards=document.createDocumentFragment();
            for(const saga of sagas){
                sagaSelect.add(new Option(saga.nome,saga.id));
                const btn=botaoAcao('',()=>selecionarSaga(saga.id),cards);
                btn.className='saga-card';btn.dataset.saga=saga.id;
                const art=document.createElement('div');art.className='art';
                const img=document.createElement('img');img.src=saga.imagem;img.alt='';img.loading='lazy';
                img.onerror=()=>{img.remove();art.textContent='🎬'};
                art.append(img);btn.append(art);
                texto('span',saga.nome,btn);
            }
            sagaCards.replaceChildren(cards);
        }catch(e){
            sagaCards.textContent='Não foi possível carregar as sagas.';
            return;
        }
    }
    sagaModal.querySelector('#saga-remover')?.remove();
    if(sagaSelect.value){
        const remover=botaoAcao('Todas as sagas',()=>selecionarSaga(''),sagaModal);
        remover.id='saga-remover';sagaCards.before(remover);
    }
    for(const card of sagaCards.querySelectorAll('button'))card.setAttribute('aria-pressed',String(card.dataset.saga===sagaSelect.value));
}
sagaBotao.onclick=abrirSagas;
function mostrarFiltrosAtivos(){
    const barra=document.querySelector('#filtros-ativos');
    sagaBotao.textContent=sagaSelect.value?'Sagas · '+sagaSelect.selectedOptions[0].text:'Sagas';
    barra.replaceChildren();
    const filtrosVisiveis=aba==='favoritos'?filtrosDisponiveis.filter(([id])=>id!=='ordenar'):filtrosDisponiveis;
    barra.hidden=!filtrosVisiveis.some(([id,,padrao])=>document.getElementById(id).value!==padrao);
    if(barra.hidden)return;
    for(const [id,nome,padrao] of filtrosVisiveis){
        const select=document.getElementById(id);
        if((select.value===padrao&&id!=='ordenar')||!select.selectedOptions.length)continue;
        texto('span',nome+': '+select.selectedOptions[0].text,barra);
    }
    botaoAcao('Limpar todos os filtros',()=>{
        for(const [id,,padrao] of filtrosVisiveis)document.getElementById(id).value=padrao;
        aplicarFiltros();
        document.querySelector(aba==='favoritos'?'#tipo':'#ordenar').focus();
    },barra).className='limpar-filtros';
}
function aplicarFiltros(){
    mostrarFiltrosAtivos();
    if(aba==='continuar')mostrarContinuar();else render();
    if(aba==='catalogo')carregarContinuar();
}
document.querySelector('#busca').oninput=()=>{clearTimeout(tempoBusca);if(aba==='catalogo'||aba==='favoritos')tempoBusca=setTimeout(iniciarCatalogo,600);else render()};for(const [id] of filtrosDisponiveis)document.getElementById(id).onchange=aplicarFiltros;atualizar().finally(()=>{iniciarCatalogo();carregarContinuar()});setInterval(()=>{if(aba==='downloads')atualizar();else if(aba==='catalogo')atualizar()},15000);
</script></html>'''

def rotina_extracao_automatica():
    verificados={};hashes=set();proxima_carga=0
    while not ENCERRAR_NOVIDADES.is_set():
        try:
            if time.monotonic()>=proxima_carga:
                entries=itens();hashes={x.get('hash') for x in entries if x.get('hash') and not x.get('direto')};proxima_carga=time.monotonic()+120
            with LOCK:torrents=json.loads(api('torrents/info'))
            presentes=set()
            for t in torrents:
                h=t.get('hash','').lower()
                if h not in hashes or t.get('progress',0)<1:continue
                presentes.add(h)
                fingerprint=(t.get('save_path',''),t.get('size',0),t.get('completion_on',0))
                if verificados.get(h)==fingerprint:continue
                with LOCK:files=json.loads(api('torrents/files?'+urllib.parse.urlencode({'hash':h})))
                if not isinstance(files,list) or not files:continue
                resultado=extracao_automatica.garantir(t,files)
                if resultado['estado']!='erro':verificados[h]=fingerprint
            verificados={h:v for h,v in verificados.items() if h in presentes}
        except Exception as exc:
            print('Falha ao verificar extração automática:',str(exc)[:250],flush=True)
        ENCERRAR_NOVIDADES.wait(15)

def recuperar_historico_biblioteca():
    try:
        entries=itens()
        with LOCK: ts=json.loads(api('torrents/info'))
        def arquivos(h):
            with LOCK:return json.loads(api('torrents/files?'+urllib.parse.urlencode({'hash':h})))
        player.biblioteca(entries,ts,arquivos)
        animefire_direto.biblioteca(entries,videos(),player)
    except Exception as exc:
        print('Não foi possível recuperar histórico dos vídeos já baixados:',str(exc)[:200],flush=True)

def estados_torrent(h):
    with LOCK:return json.loads(api('torrents/pieceStates?'+urllib.parse.urlencode({'hash':h})))
torrent_hls.configurar(videos=videos,states=estados_torrent)
torrent_formatos.configurar(api=api,api_lock=LOCK)
assistir_temporario.configurar(api=api,q_lock=LOCK,corrigir=corrigir_magnet,streams=preparar_streams,videos=videos,stream_lock=STREAMS_LOCK,stream_mapping=STREAMS,stop_hls=torrent_hls.parar,extrair_auto=extracao_automatica.garantir,aguardar_extracao=extracao_automatica.aguardar,limpar_extracoes=extracao_automatica.limpar_registros_temporarios)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args): pass
    def authorized(self):
        return True
    def reply(self, code, content, ctype='text/plain; charset=utf-8', headers=()):
        data=content.encode('utf-8'); self.send_response(code); self.send_header('Content-Type',ctype); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(data)))
        for k,v in headers: self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        u=urllib.parse.urlparse(self.path)
        if not self.authorized(): return self.reply(403,'Acesso negado. Use o endereço completo mostrado no PC.')
        if u.path=='/':
            VERIFICAR_NOVIDADES.set(); VERIFICAR_BAIXE.set(); VERIFICAR_ANIME.set(); VERIFICAR_TORRENTHD.set()
            return self.reply(200,PAGE,'text/html; charset=utf-8')
        if u.path=='/api/filmes-manuais':
            return self.reply(200,json.dumps(filmes_manuais_drive.cadastrados(),ensure_ascii=False),'application/json; charset=utf-8')
        if u.path.startswith('/manual-drive/'):
            return filmes_manuais_drive.servir(self,u.path,u.query)
        if u.path=='/api/energia-pc':
            return self.reply(200,json.dumps(DESLIGAMENTO_PC.estado(),ensure_ascii=False),'application/json; charset=utf-8')
        if u.path=='/api/sagas':
            return self.reply(200,json.dumps(sagas_catalogo.lista(),ensure_ascii=False),'application/json; charset=utf-8')
        if u.path=='/api/continuar':
            try:
                history=historico_catalogo();seen=set();result=[]
                _,lookup=grupos_catalogo(itens_catalogo())
                genero=urllib.parse.parse_qs(u.query).get('genero',[''])[0]
                tipo=urllib.parse.parse_qs(u.query).get('tipo',[''])[0]
                if tipo not in ('','movie','tv'):raise ValueError('Tipo inválido')
                saga=urllib.parse.parse_qs(u.query).get('saga',[''])[0][:40]
                with tmdb_dados.LOCK:cache_sagas=tmdb_dados.CACHE.copy() if saga else {}
                plataforma=urllib.parse.parse_qs(u.query).get('streaming',[''])[0][:30]
                originais,_,_=streaming_catalogo.dados(plataforma)
                with closing(player.db()) as db:
                    db.execute('CREATE TABLE IF NOT EXISTS continuar_ocultos (pagina TEXT PRIMARY KEY, ocultado REAL NOT NULL)')
                    ocultos=dict(db.execute('SELECT pagina,ocultado FROM continuar_ocultos'))
                for v in history:
                    group=lookup.get(v['pagina'])
                    if not group:continue
                    if not grupo_genero(group,genero):continue
                    if not grupo_tipo(group,tipo):continue
                    if not sagas_catalogo.corresponde(group,saga,cache_sagas):continue
                    if plataforma and not streaming_catalogo.corresponde(group,originais):continue
                    name=v['titulo'].strip().casefold()
                    if not name or name in seen:continue
                    if v['historico']['atualizado']<=ocultos.get(v['pagina'],0):continue
                    seen.add(name);result.append(v)
                return self.reply(200,json.dumps(result[:30],ensure_ascii=False),'application/json; charset=utf-8')
            except Exception as e:return self.reply(500,json.dumps({'erro':str(e)}),'application/json; charset=utf-8')
        if u.path=='/api/espaco':
            try:
                def espaco(path):
                    usage=shutil.disk_usage(path)
                    return {'caminho':str(path),'livre':usage.free,'total':usage.total}
                return self.reply(200,json.dumps({'servidor':espaco(PASTA),'videos':espaco(videos())}),'application/json')
            except Exception as e:return self.reply(500,json.dumps({'erro':str(e)}),'application/json')
        if u.path=='/api/reserva-streaming':
            return self.reply(200,json.dumps({'segundos':reserva_streaming.ler(),'minimo':reserva_streaming.MINIMO,'maximo':reserva_streaming.MAXIMO}),'application/json; charset=utf-8')
        if u.path=='/api/roku/ficha':
            try:
                pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]; entries=itens(); catalogo=itens_catalogo(entries)
                item=next((x for x in catalogo if x['pagina']==pagina),None)
                if not item:return self.reply(404,'Título não encontrado')
                _,lookup=grupos_catalogo(catalogo)
                grupo=lookup.get(pagina,[item]);paginas=set(x['pagina'] for x in grupo)
                rc_paginas={x['pagina'] for x in grupo if x.get('redecanais_metadados')}
                try:
                    rc_episodios=redecanais_metadados.episodios(rc_paginas)
                except (OSError,sqlite3.Error) as exc:
                    print('RedeCanais metadata episodes: '+str(exc)[:200],flush=True)
                    rc_episodios=[]
                if item.get('redecanais_metadados'):
                    item=next((x for x in grupo if not x.get('redecanais_metadados')),item)
                    pagina=item['pagina']
                relacionados=[x for x in grupo if not x.get('redecanais_metadados') and not x.get('animefire_titulo') and not x.get('direto')]
                relacionados.extend(redecanais_direto.fontes(grupo))
                relacionados.extend(x for x in grupo if x.get('embedy_url') or x.get('manual_drive'))
                for x in grupo:
                    if x.get('animefire_titulo') or x.get('filmeflix_titulo'):relacionados.extend(animefire_direto.episodios_pagina(x['pagina']))
                    if x.get('embedy_serie'):relacionados.extend(animefire_direto.embedy_direto.episodios_serie(x['pagina']))
                relacionados=list({x['id']:x for x in relacionados}.values())
                downloads_diretos=animefire_direto.estado()
                relacionados=abyss_duplicatas.filtrar(relacionados,downloads_diretos)
                with LOCK: ts=json.loads(api('torrents/info'))
                torrents={t['hash'].lower():t for t in ts}
                torrents.update(downloads_diretos)
                arquivos_cache={}
                def arquivos(h):
                    if h not in arquivos_cache:
                        with LOCK:arquivos_cache[h]=json.loads(api('torrents/files?'+urllib.parse.urlencode({'hash':h})))
                    return arquivos_cache[h]
                hashes={x['hash'] for x in relacionados if x['hash']}
                biblioteca=player.biblioteca(entries,ts,arquivos)
                biblioteca.extend(animefire_direto.biblioteca(entries,videos(),player))
                vids=[v for v in biblioteca if v['hash'] in hashes]
                versions=[];extracoes=extracao_automatica.mapa_status()
                for x in relacionados:
                    v={k:value for k,value in x.items() if k!='link'}
                    if not v.get('temporada'):v['temporada']=catalogo_grupos.temporada(x)
                    v['pacote_episodios']=organizacao_torrent.pacote(x)
                    t=torrents.get(x['hash'])
                    if t:v['download']={'hash':x['hash'],'progress':t.get('progress',0),'state':t.get('state',''),'direto':bool(x.get('direto')),'extracao':extracoes.get(x['hash'])}
                    if t and not x.get('direto'):
                        try:
                            confirmado=formatos_video(*(f.get('name','') for f in arquivos(x['hash'])))
                            if confirmado:v['formato_video']=confirmado
                        except Exception:pass
                    if not v.get('formato_video'):v['formato_video']=formatos_video(v.get('formato'),v.get('versao'))
                    versions.append(v)
                versions.sort(key=lambda v:not bool(v.get('direto')))
                if item.get('redecanais_metadados'):
                    metadata=redecanais_metadados.metadata(item,tmdb_dados,imdb_dados,prioridade=True)
                else:
                    tmdb_dados.agendar(pagina,item['nome'],True,tipo_esperado='movie' if item.get('manual_drive') else None,imdb_id=item.get('manual_imdb'))
                    metadata=imdb_dados.metadata(pagina,tmdb_dados.resultado(pagina))
                hist=[v for v in historico_catalogo() if v.get('pagina') in paginas]
                historico_ids={v['id'] for v in hist}
                for v in vids:
                    if v.get('historico') and v['id'] not in historico_ids:hist.append(v)
                hist.sort(key=lambda x:x.get('historico',{}).get('atualizado',0),reverse=True)
                tipo_obra=tipo_ficha(item,grupo,metadata)
                episodios_ficha=[] if tipo_obra=='movie' else compor_episodios(item,versions,vids,metadata,hist,paginas-rc_paginas)
                if tipo_obra!='movie':episodios_ficha=redecanais_metadados.combinar_episodios(episodios_ficha,rc_episodios)
                if tipo_obra=='tv' or episodios_ficha:
                    for v in versions:
                        chave=chave_episodio(v)
                        if chave and not v['pacote_episodios']:
                            v['temporada'],v['numero']=chave
                temporadas=[] if tipo_obra=='movie' else sorted(set(catalogo_grupos.temporada(x) for x in grupo+relacionados if catalogo_grupos.temporada(x)))
                temporadas=sorted(set(temporadas)|{e['temporada'] for e in episodios_ficha})
                data={'item':{k:v for k,v in item.items() if k!='link'},'metadata':metadata,'tipo_obra':tipo_obra,'versoes':versions,'videos':vids,'historico':hist,'episodios_ficha':episodios_ficha,'temporadas':temporadas,'favorito':favoritos.contem(grupo,favoritos.paginas()),'somente_metadados':False,'redecanais_metadados':bool(rc_paginas)}
                return self.reply(200,json.dumps(data,ensure_ascii=False),'application/json; charset=utf-8')
            except Exception as e:return self.reply(500,json.dumps({'erro':str(e)}),'application/json')
        if u.path.startswith('/legendas/'):
            try:
                m=re.fullmatch(r'/legendas/([0-9a-f]{64})\.(srt|vtt)',u.path)
                if not m: return self.reply(404,'Legenda não encontrada')
                shift=urllib.parse.parse_qs(u.query).get('ajuste',['0'])[0]
                filme=filmes_manuais_drive.buscar(m.group(1))
                conteudo=filme['legenda'] if filme and filme['legenda'] else None
                return self.reply(200,subdl_legendas.render(m.group(1),m.group(2),shift,conteudo=conteudo),'text/vtt; charset=utf-8' if m.group(2)=='vtt' else 'application/x-subrip; charset=utf-8')
            except Exception as exc:return self.reply(400,str(exc))
        if u.path=='/draquina-icone.ico':
            data=(PASTA/'draquina_icone.ico').read_bytes()
            self.send_response(200);self.send_header('Content-Type','image/x-icon');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','public, max-age=86400');self.end_headers();self.wfile.write(data);return
        if u.path=='/draquina-gatos.jpg':
            data=(PASTA/'draquina_gatos.jpg').read_bytes()
            self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','public, max-age=86400');self.end_headers();self.wfile.write(data);return
        if u.path=='/hls.min.js':
            return self.reply(200,(PASTA/'hls.min.js').read_text(encoding='utf8'),'application/javascript; charset=utf-8')
        if u.path.startswith(('/animefire/','/ts-hls/','/torrent-hls/')):
            inicio=urllib.parse.parse_qs(u.query).get('inicio',['0'])[0]
            if u.path.startswith('/animefire/'):
                return self.servir_animefire(u.path,inicio)
            if u.path.startswith('/ts-hls/'):
                return ts_stream.serve_hls(self,u.path,inicio)
            return self.servir_torrent_hls(u.path,inicio)
        if u.path=='/api/animefire/episodios':
            pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]
            result=animefire_direto.episodios_pagina(pagina)
            return self.reply(200,json.dumps([{k:v for k,v in x.items() if k!='link'} for x in result],ensure_ascii=False),'application/json; charset=utf-8')
        if u.path=='/tmdb-logo.svg':
            return self.reply(200,(PASTA/'tmdb_logo.svg').read_text(encoding='utf8'),'image/svg+xml; charset=utf-8')
        if u.path=='/api/tmdb':
            pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]
            item=next((x for x in itens_catalogo() if x['pagina']==pagina),None)
            if not item:return self.reply(404,'Título não encontrado')
            if item.get('redecanais_metadados'):
                info=redecanais_metadados.metadata(item,tmdb_dados,imdb_dados,prioridade=True)
                return self.reply(200,json.dumps(info,ensure_ascii=False),'application/json; charset=utf-8')
            tmdb_dados.agendar(pagina,item['nome'],True,tipo_esperado='movie' if item.get('manual_drive') else None,imdb_id=item.get('manual_imdb'))
            return self.reply(200,json.dumps(imdb_dados.metadata(pagina,tmdb_dados.resultado(pagina)),ensure_ascii=False),'application/json; charset=utf-8')
        if u.path=='/api/seeds':
            try:
                pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]
                entries=itens();item=next((x for x in entries if x['pagina']==pagina),None)
                if not item:return self.reply(404,json.dumps({'erro':'Título não encontrado'}),'application/json; charset=utf-8')
                _,lookup=grupos_catalogo(entries)
                related=[dict(x,link=corrigir_magnet(x['link'])) for x in lookup.get(pagina,[item]) if not x.get('direto')]
                consulta_seeds=[];mapa_seeds={}
                for fonte in related:
                    wire=deduplicar.identificador(fonte['link']) or fonte['hash']
                    consulta_seeds.append(dict(fonte,hash=wire))
                    mapa_seeds.setdefault(wire,set()).add(fonte['hash'])
                dados={}
                for wire,valor in torrent_seeds.consultar(consulta_seeds).items():
                    for h in mapa_seeds.get(wire,()):dados[h]=valor.copy()
                try:
                    with LOCK:ativos=json.loads(api('torrents/info'))
                    for ativo in ativos:
                        h=str(ativo.get('hash','')).lower();d=dados.get(h)
                        if d is None or d.get('estado')=='pronto':continue
                        total=ativo.get('num_complete');conectados=ativo.get('num_seeds')
                        if isinstance(total,int) and total>0:d.update(estado='pronto',seeds=total,origem='qbittorrent')
                        elif isinstance(conectados,int) and conectados>0:d.update(estado='pronto',seeds=conectados,origem='conectados')
                except Exception:pass
                for h,formato in torrent_formatos.consultar(related).items():dados.setdefault(h,{}).update(formato)
                return self.reply(200,json.dumps(dados,ensure_ascii=False),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path=='/api/catalogo-web':
            try:
                params=urllib.parse.parse_qs(u.query)
                offset=int(params.get('offset',['0'])[0])
                if offset<0 or offset>1000000:raise ValueError('Página inválida')
                dados=catalogo_pagina(params,offset,TAMANHO_PAGINA_WEB)
                return self.reply(200,json.dumps(dados,ensure_ascii=False),'application/json; charset=utf-8')
            except ValueError as exc:return self.reply(400,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path=='/api/catalogo-status':
            try:
                with LOCK:ts=json.loads(api('torrents/info'))
                extracoes=extracao_automatica.mapa_status();downloads={x['hash'].lower():{'progress':x['progress'],'state':x['state'],'extracao':extracoes.get(x['hash'].lower())} for x in ts}
                downloads.update(animefire_direto.estado())
                return self.reply(200,json.dumps(downloads),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path=='/api/atualizacao':
            with ESTADO_ATUALIZACAO_LOCK: estado = {k:v.copy() for k,v in ESTADO_ATUALIZACAO.items()}
            estado['redecanais'] = coletar_redecanais.estado_importacao()
            estado['embedy'] = coletar_embedyplayer.estado()
            pausas=importacoes.pausadas()
            estado['controles']=[controle_importacao(fonte,estado.get(fonte),pausas) for fonte in importacoes.FONTES]
            return self.reply(200,json.dumps(estado),'application/json; charset=utf-8')
        if u.path=='/api/revisao-seeds':
            try:
                offset=max(0,int(urllib.parse.parse_qs(u.query).get('offset',['0'])[0]))
                categoria=urllib.parse.parse_qs(u.query).get('categoria',['zero'])[0]
                return self.reply(200,json.dumps(revisao_seeds_lista(offset,categoria),ensure_ascii=False),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path.startswith('/api/roku/'):
            try:
                params=urllib.parse.parse_qs(u.query)
                if u.path=='/api/roku/catalogo':
                    pagina=max(0,int(params.get('pagina',['0'])[0]))
                    data=catalogo_pagina(params,pagina*40,40,roku=True)
                elif u.path=='/api/roku/streamings':
                    data=streaming_catalogo.lista()
                elif u.path=='/api/roku/generos':
                    todos={'anime':'Anime'}
                    groups,_=grupos_catalogo(itens_catalogo())
                    for group in groups:
                        if grupo_e_anime(group):continue
                        for x in group:
                            for gid,nome in zip(x.get('genero_ids') or [],x.get('generos') or []):todos[str(gid)]=nome
                    data=[{'id':k,'nome':v} for k,v in sorted(todos.items(),key=lambda p:p[1].casefold())]
                    data.append({'id':'adam_driver','nome':'Adam Driver'})
                elif u.path=='/api/roku/versoes':
                    url=params.get('url',[''])[0];data=[{k:v for k,v in x.items() if k!='link'} for x in itens() if x['pagina']==url]
                elif u.path=='/api/roku/downloads':
                    with LOCK:ts=json.loads(api('torrents/info'))
                    ativos={x['hash'].lower():x for x in ts};ativos.update(animefire_direto.estado());data=[];vistos=set();extracoes=extracao_automatica.mapa_status()
                    for x in itens():
                        h=x['hash'];t=ativos.get(h)
                        if not h or not t or h in vistos:continue
                        vistos.add(h);data.append({'nome':x['nome'],'hash':h,'episodio':x.get('episodio',''),'imagem':x['imagem'],'fonte':x['fonte'],'progress':t['progress'],'state':t['state'],'direto':bool(x.get('direto')),'extracao':extracoes.get(h)})
                else:return self.reply(404,'Não encontrado')
                return self.reply(200,json.dumps(data),'application/json; charset=utf-8')
            except Exception as e:return self.reply(500,str(e))
        if u.path=='/api/biblioteca':
            try:
                entries=itens()
                with LOCK: ts=json.loads(api('torrents/info'))
                def arquivos(hash_):
                    with LOCK:return json.loads(api('torrents/files?'+urllib.parse.urlencode({'hash':hash_})))
                result=player.biblioteca(entries,ts,arquivos)
                result.extend(animefire_direto.biblioteca(entries,videos(),player))
                return self.reply(200,json.dumps(result),'application/json; charset=utf-8')
            except Exception as e:return self.reply(500,str(e))
        if u.path.startswith('/video/'):
            vid=u.path[len('/video/'): ]
            filme=filmes_manuais_drive.buscar(vid)
            if filme:
                with player.LOCK: info=player.VIDEOS.get(vid)
                if info and info['path'].is_file():return self.servir_video(vid)
                return filmes_manuais_drive.servir_arquivo(self,filme['drive_id'],filme['recurso'])
            if ts_stream.serve_direct(self,vid):return
            with STREAMS_LOCK: stream=STREAMS.get(vid)
            if stream:return self.servir_stream(stream)
            return self.servir_video(vid)
        if u.path=='/api/lista':
            try:
                entries=[{k:v for k,v in x.items() if k!='link'} for x in itens()]
                with LOCK: ts=json.loads(api('torrents/info'))
                stream_por_hash={}
                extracoes=extracao_automatica.mapa_status();downloads={x['hash'].lower():{'progress':x['progress'], 'state':x['state'],'extracao':extracoes.get(x['hash'].lower())} for x in ts}
                downloads.update(animefire_direto.estado())
                return self.reply(200,json.dumps({'itens':entries,'downloads':downloads,'streams':stream_por_hash,'erro':''}),'application/json; charset=utf-8')
            except Exception as e: return self.reply(500,str(e))
        return self.reply(404,'Não encontrado')
    def servir_torrent_hls(self, caminho, inicio=0):
        match=re.fullmatch(r'/torrent-hls/([0-9a-f]{64})/(playlist\.m3u8|segment-\d{6}\.ts)',caminho)
        if not match:return self.reply(404,'Não encontrado')
        vid,nome=match.groups();path=torrent_hls.servir(vid,nome)
        if not path:return self.reply(404,'Trecho ainda não disponível.')
        try:
            data=path.read_bytes();ctype='application/vnd.apple.mpegurl' if nome.endswith('.m3u8') else 'video/mp2t'
            if nome.endswith('.m3u8'):data=torrent_hls.playlist_inicio(data,inicio)
            self.send_response(200);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,OSError):pass

    def servir_animefire(self, caminho, inicio=0):
        match=re.fullmatch(r'/animefire/([0-9a-f]{40})/(local\.m3u8|init\.mp4|[0-9]{6}\.(?:m4s|ts))',caminho)
        if not match:return self.reply(404,'Não encontrado')
        h,nome=match.groups()
        if not any(x.get('direto') and x['hash']==h for x in animefire_direto.listar()) and not assistir_temporario.autorizado_hash(h):return self.reply(404,'Não encontrado')
        folder=(animefire_direto.ROOT/'player_cache'/'animefire'/h).resolve()
        path=folder/nome
        deadline=time.monotonic()+40
        while not path.is_file() and time.monotonic()<deadline:
            current=animefire_direto.estado().get(h,{})
            if current.get('state') not in ('downloading',):break
            time.sleep(.25)
        if not path.is_file():return self.reply(503,'Trecho ainda não disponível; retome o download.')
        try:
            data=path.read_bytes()
            if nome=='local.m3u8':data=torrent_hls.playlist_inicio(data,inicio)
            ctype={'local.m3u8':'application/vnd.apple.mpegurl','init.mp4':'video/mp4'}.get(nome,'video/mp2t' if nome.endswith('.ts') else 'video/iso.segment')
            self.send_response(200);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,OSError):pass

    def servir_stream(self, info):
        size=info['size'];start=0;end=size-1;rang=self.headers.get('Range')
        if rang:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',rang.strip())
            if not m or not (m.group(1) or m.group(2)):return self.reply(400,'Intervalo inválido')
            if m.group(1):start=int(m.group(1));end=min(int(m.group(2)),end) if m.group(2) else end
            else:start=max(0,size-int(m.group(2)))
            if start>=size or start>end:
                self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.end_headers();return
        def states():
            with LOCK:return json.loads(api('torrents/pieceStates?'+urllib.parse.urlencode({'hash':info['hash']})))
        def aguardar(a,b,timeout=45):
            deadline=time.monotonic()+timeout
            while time.monotonic()<deadline:
                if torrent_stream.available(states(),info['piece'],info['offset'],a,b):return True
                time.sleep(1)
            return False
        try:
            if not aguardar(start,min(end,start+65535)):return self.reply(503,'Trecho ainda não disponível. Tente novamente.')
            self.send_response(206 if rang else 200);self.send_header('Content-Type','video/mp4');self.send_header('Accept-Ranges','bytes');self.send_header('Content-Length',str(end-start+1));self.send_header('Cache-Control','no-store')
            if rang:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers();pos=start
            while pos<=end:
                end_piece=min(end,((info['offset']+pos)//info['piece']+1)*info['piece']-info['offset']-1,pos+1024*1024-1)
                if not aguardar(pos,end_piece):break
                path=info['path']
                if not path.exists() and str(path).endswith('.!qB'):path=Path(str(path)[:-4])
                with path.open('rb') as f:f.seek(pos);block=f.read(end_piece-pos+1)
                if not block:break
                self.wfile.write(block);pos+=len(block)
        except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError,OSError):pass

    def servir_video(self,vid):
        try:
            path=player.pronto(vid); size=path.stat().st_size
            if size<=0:raise ValueError('Vídeo vazio')
            start=0;end=size-1;rang=self.headers.get('Range')
            if rang:
                m=re.fullmatch(r'bytes=(\d*)-(\d*)',rang.strip())
                if not m or not (m.group(1) or m.group(2)):raise ValueError('Intervalo inválido')
                if m.group(1):start=int(m.group(1));end=min(int(m.group(2)),end) if m.group(2) else end
                else:start=max(0,size-int(m.group(2)))
                if start>=size or start>end:
                    self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.end_headers();return
            self.send_response(206 if rang else 200);self.send_header('Content-Type',mimetypes.guess_type(str(path))[0] or 'application/octet-stream');self.send_header('Accept-Ranges','bytes');self.send_header('Content-Length',str(end-start+1));self.send_header('Cache-Control','no-store')
            if rang:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            with path.open('rb') as f:
                f.seek(start);restante=end-start+1
                while restante:
                    bloco=f.read(min(1024*1024,restante))
                    if not bloco:break
                    self.wfile.write(bloco);restante-=len(bloco)
        except (ConnectionResetError,BrokenPipeError):pass
        except Exception as exc:self.reply(400,str(exc))
    def do_POST(self):
        if not self.authorized() or self.path not in ('/api/baixar', '/api/controle', '/api/arquivos', '/api/extrair', '/api/extracao', '/api/converter', '/api/conversao', '/api/progresso', '/api/atualizar-repositorio', '/api/revisar-titulo', '/api/status-titulo', '/api/assistir/iniciar', '/api/assistir/status', '/api/assistir/parar', '/api/assistir/proximo', '/api/legendas/buscar', '/api/legendas/baixar', '/api/legendas/listar', '/api/favoritos', '/api/continuar/remover', '/api/revisao-seeds/remover','/api/reserva-streaming','/api/redecanais/importacao','/api/importacoes','/api/energia-pc','/api/filmes-manuais'): return self.reply(403,'Acesso negado')
        host=self.headers.get('Host','')
        origens={'http://'+host}
        if self.path in ('/api/energia-pc','/api/filmes-manuais'):origens.add('https://'+host)
        if self.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json' or self.headers.get('Origin') not in origens: return self.reply(403,'Origem inválida')
        try:
            if int(self.headers.get('Content-Length','0')) > 1024: raise ValueError('Pedido muito grande')
            dados=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
            if self.path=='/api/filmes-manuais':
                if dados.get('acao')=='salvar':
                    pagina=filmes_manuais_drive.salvar(dados)
                    filme=filmes_manuais_drive.buscar(pagina,'pagina')
                    tmdb_dados.agendar(pagina,filme['nome'],True,tipo_esperado='movie',imdb_id=filme['imdb_id'])
                elif dados.get('acao')=='remover':
                    filme=filmes_manuais_drive.buscar(dados.get('id'))
                    if filme and filme['hash'] in animefire_direto.estado():
                        raise ValueError('Remova primeiro o download no menu Downloads.')
                    filmes_manuais_drive.remover(dados.get('id'))
                else:raise ValueError('Ação inválida.')
                return self.reply(200,'{"ok":true}','application/json')
            if self.path=='/api/energia-pc':
                estado=DESLIGAMENTO_PC.definir(dados.get('acao'),dados.get('minutos'))
                return self.reply(200,json.dumps(estado,ensure_ascii=False),'application/json; charset=utf-8')
            if self.path=='/api/importacoes':
                fonte=dados.get('fonte')
                pausa=dados.get('pausada')
                if not isinstance(fonte,str) or fonte not in importacoes.FONTES or type(pausa) is not bool:
                    raise ValueError('Fonte ou estado de importação inválido.')
                if fonte=='redecanais':
                    coletar_redecanais.definir_pausa(pausa)
                else:
                    if fonte=='embedy':coletar_embedyplayer.bloquear_fila(pausa)
                    importacoes.definir(fonte,pausa)
                gatilho=gatilhos_importacao().get(fonte)
                if gatilho:gatilho.set()
                if not pausa:retomar_importador(fonte)
                return self.reply(200,json.dumps(controle_importacao(fonte),ensure_ascii=False),'application/json; charset=utf-8')
            if self.path=='/api/redecanais/importacao':
                coletar_redecanais.definir_pausa(dados.get('pausada'))
                VERIFICAR_REDECANAIS.set()
                return self.reply(200,json.dumps(coletar_redecanais.estado_importacao(),ensure_ascii=False),'application/json; charset=utf-8')
            if self.path=='/api/reserva-streaming':
                segundos=reserva_streaming.salvar(dados.get('segundos'))
                return self.reply(200,json.dumps({'segundos':segundos}),'application/json; charset=utf-8')
            if self.path=='/api/revisao-seeds/remover':
                total=remover_seeds_selecionados(dados.get('ids'),dados.get('categoria','zero'))
                return self.reply(200,json.dumps({'removidos':total}),'application/json; charset=utf-8')
            if self.path=='/api/continuar/remover':
                pagina=dados.get('pagina',''); entries=itens_catalogo(); _,lookup=grupos_catalogo(entries); grupo=lookup.get(pagina)
                if not grupo:raise ValueError('Título não encontrado no catálogo.')
                paginas={x.get('pagina') for x in grupo if x.get('pagina')}
                with closing(player.db()) as db:
                    db.execute('CREATE TABLE IF NOT EXISTS continuar_ocultos (pagina TEXT PRIMARY KEY, ocultado REAL NOT NULL)')
                    db.executemany('INSERT OR REPLACE INTO continuar_ocultos VALUES (?,?)',[(p,time.time()) for p in paginas]);db.commit()
                return self.reply(200,json.dumps({'ok':True}),'application/json')
            if self.path=='/api/favoritos':
                pagina=dados.get('pagina','');ativo=dados.get('ativo')
                if not isinstance(ativo,bool):raise ValueError('Estado do favorito inválido.')
                entries=itens_catalogo();_,lookup=grupos_catalogo(entries);grupo=lookup.get(pagina)
                if not grupo:raise ValueError('Título não encontrado no catálogo.')
                favoritos.definir(grupo,ativo)
                return self.reply(200,json.dumps({'favorito':ativo}),'application/json; charset=utf-8')
            if self.path.startswith('/api/legendas/'):
                if self.path.endswith('/buscar'): resultado=subdl_legendas.busca(dados)
                elif self.path.endswith('/baixar'): resultado=subdl_legendas.baixar(dados)
                else:
                    resultado=subdl_legendas.listar(dados)
                    legenda=filmes_manuais_drive.legenda_item(dados.get('pagina'))
                    if legenda:resultado.insert(0,legenda)
                return self.reply(200,json.dumps(resultado,ensure_ascii=False),'application/json; charset=utf-8')
            if self.path.startswith('/api/assistir/'):
                if self.path=='/api/assistir/iniciar':
                    item_id=dados.get('id')
                    if not isinstance(item_id,str):raise ValueError('Fonte inválida.')
                    if item_id.startswith('rc-br4:'):
                        item=redecanais_direto.localizar(item_id)
                    else:
                        item=next((x for x in itens() if x['id']==item_id),None) or animefire_direto.localizar_id(item_id)
                    validar_fonte_torrent(item)
                    experimental=dados.get('experimental',False)
                    retomar=dados.get('retomar',True)
                    if not isinstance(experimental,bool) or not isinstance(retomar,bool):raise ValueError('Modo de reprodução inválido.')
                    if item and not item.get('direto'):
                        item=dict(item)
                        item['tipo']=item.get('tipo') or tmdb_dados.resultado(item.get('pagina','')).get('tipo') or catalogo_grupos.tipo(item)
                    result=assistir_temporario.iniciar(item,experimental,dados.get('episodio_alvo'),retomar)
                elif self.path=='/api/assistir/status':
                    consultar=assistir_temporario.manter if dados.get('manter') is True else assistir_temporario.status
                    result=consultar(dados.get('sessao'))
                elif self.path=='/api/assistir/proximo':
                    if dados.get('id') and dados.get('posicao') is not None and dados.get('duracao') is not None:
                        ts_stream.save_progress(dados.get('id'),dados.get('posicao'),dados.get('duracao'))
                        assistir_temporario.registrar_modo(dados.get('sessao'),dados.get('id'))
                    result=assistir_temporario.proximo(dados.get('sessao'),dados.get('direcao',1))
                else:
                    assistir_temporario.liberar(dados.get('sessao'),dados.get('id'),dados.get('posicao'),dados.get('duracao'))
                    result={'ok':True}
                return self.reply(200,json.dumps(result,ensure_ascii=False),'application/json; charset=utf-8')
            if self.path in ('/api/revisar-titulo','/api/status-titulo'):
                pagina=dados.get('pagina','')
                _,lookup=grupos_catalogo(itens_catalogo())
                grupo=lookup.get(pagina)
                if not grupo:raise ValueError('Título não encontrado no catálogo')
                alvos=origens_revisao(grupo)
                if not alvos:raise ValueError('Nenhuma origem disponível para atualizar esta obra.')
                with closing(sqlite3.connect(DB,timeout=30)) as db:
                    if self.path=='/api/revisar-titulo':
                        for url,fonte in alvos.items():
                            revisar_versoes.solicitar(db,fonte,url)
                    resultados=[(fonte,revisar_versoes.status(db,url)) for url,fonte in alvos.items()]
                resultado=estado_revisao(resultados)
                if resultado['estado'] in ('concluida','erro'):
                    with CATALOGO_CACHE_LOCK:
                        CATALOGO_CACHE['ate']=CATALOGO_RC_CACHE['ate']=0
                return self.reply(200,json.dumps(resultado,ensure_ascii=False),'application/json; charset=utf-8')
            if self.path == '/api/atualizar-repositorio':
                with ESTADO_ATUALIZACAO_LOCK:
                    for nome in ('planeta','baixe','anime','torrenthd','apache','filmeflix','animefire'):
                        if ESTADO_ATUALIZACAO[nome]['estado'] not in ('aguardando_importacao','verificando'):
                            ESTADO_ATUALIZACAO[nome] = {'estado':'solicitado','mensagem':'Verificação solicitada'}
                VERIFICAR_NOVIDADES.set(); VERIFICAR_BAIXE.set(); VERIFICAR_ANIME.set(); VERIFICAR_TORRENTHD.set(); VERIFICAR_APACHE.set(); VERIFICAR_FILMEFLIX.set(); VERIFICAR_ANIMEFIRE.set(); VERIFICAR_REDECANAIS.set(); VERIFICAR_EMBEDY.set()
                return self.reply(200,json.dumps({'ok':True}),'application/json')
            if self.path == '/api/conversao':
                return self.reply(200,json.dumps(player.status_conversao(dados.get('id'))),'application/json')
            if self.path == '/api/converter':
                vid=dados.get('id');player.video(vid)
                with player.LOCK: info=player.VIDEOS[vid].copy()
                if info.get('direto'):raise ValueError('O episódio já está em MP4.')
                with LOCK: api('torrents/stop',{'hashes':info['hash']})
                return self.reply(200,json.dumps(player.iniciar_conversao(vid)),'application/json')
            if self.path == '/api/progresso':
                filme=filmes_manuais_drive.buscar(dados.get('id'))
                if filme:
                    item=dict(filme)
                    item.update(fonte='Google Drive',imagem=tmdb_dados.resumo(filme['pagina']).get('imagem',''))
                    player.progresso(filme['id'],dados.get('posicao'),dados.get('duracao'),contexto=filmes_manuais_drive.contexto_video(item))
                    assistir_temporario.registrar_modo(dados.get('sessao'),filme['id'])
                    return self.reply(200,'{"ok":true}','application/json')
                if ts_stream.save_progress(dados.get('id'),dados.get('posicao'),dados.get('duracao')):
                    assistir_temporario.registrar_modo(dados.get('sessao'),dados.get('id'))
                    return self.reply(200,json.dumps({'ok':True}),'application/json')
                # Refresh direct registrations even when a library request cleared the player registry.
                direct=animefire_direto.listar()
                animefire_direto.biblioteca(direct,videos(),player)
                # Somente vídeos concluídos são registrados para reprodução.
                with STREAMS_LOCK: stream=STREAMS.get(dados.get('id'))
                if stream:
                    with player.LOCK:player.VIDEOS[dados.get('id')]={'hash':stream['hash'],'path':stream['path'],'base':stream['base'],'original':stream['original']}
                player.progresso(dados.get('id'),dados.get('posicao'),dados.get('duracao'))
                assistir_temporario.registrar_modo(dados.get('sessao'),dados.get('id'))
                return self.reply(200,json.dumps({'ok':True}),'application/json')
            if self.path in ('/api/arquivos','/api/extrair','/api/extracao'):
                hash_ = dados.get('hash','')
                if self.path == '/api/extracao':
                    if not isinstance(hash_,str) or not re.fullmatch('[0-9a-f]{40}',hash_): raise ValueError('Torrent inválido')
                    chave = hash_ + ':' + str(dados.get('indice'))
                    estado=extracao_automatica.status(chave)
                    return self.reply(200,json.dumps(estado),'application/json')
                torrent, arquivos = arquivos_torrent(hash_)
                if self.path == '/api/arquivos':
                    resultado=[{'indice':f.get('index',n),'nome':f['name'],'tamanho':f['size'],'compactado':extrair_arquivos.suportado(Path(f['name'])) and f.get('progress',0)>=1} for n,f in enumerate(arquivos)]
                    return self.reply(200,json.dumps({'arquivos':resultado}),'application/json')
                indice=dados.get('indice'); caminho=arquivo_torrent(torrent,arquivos,indice); chave=hash_+':'+str(indice)
                estado=extracao_automatica.iniciar(hash_,indice,caminho,permitir_retry=True)
                if estado['estado']=='existente':raise ValueError(estado['mensagem'])
                return self.reply(200,json.dumps(estado),'application/json')
            if self.path == '/api/controle':
                hash_ = dados.get('hash', '')
                acao = dados.get('acao', '')
                if not isinstance(hash_, str) or not re.fullmatch('[0-9a-f]{40}', hash_): raise ValueError('Torrent inválido')
                if acao not in ('pausar','continuar','excluir'): raise ValueError('Ação inválida')
                item=next((x for x in itens() if x['hash']==hash_),None) or redecanais_direto.localizar(hash_,por_hash=True)
                if not item: raise ValueError('Download não pertence ao catálogo')
                if item.get('direto'):
                    animefire_direto.controlar(item,videos(),acao)
                    return self.reply(200,json.dumps({'ok':True}),'application/json')
                with LOCK:
                    atuais = json.loads(api('torrents/info'))
                    if not any(x['hash'].lower() == hash_ for x in atuais): raise ValueError('Torrent não está no qBittorrent')
                    metodo = {'pausar':'stop','continuar':'start','excluir':'delete'}[acao]
                    params = {'hashes':hash_}
                    if acao == 'excluir': params['deleteFiles'] = 'true'
                    api('torrents/' + metodo, params)
                return self.reply(200,json.dumps({'ok':True}),'application/json')
            item_id=dados['id']
            item=next((x for x in itens() if x['id']==item_id),None) or animefire_direto.localizar_id(item_id)
            if not item or item.get('animefire_titulo') or item.get('filmeflix_titulo') or item.get('embedy_serie'):raise ValueError('Escolha um episódio para baixar.')
            validar_fonte_torrent(item)
            if item.get('direto'):
                animefire_direto.iniciar(item,videos())
                return self.reply(200,json.dumps({'ok':True}),'application/json')
            with LOCK: response=api('torrents/add', {'urls':corrigir_magnet(item['link']),'savepath':videos(),'autoTMM':'false'})
            if response.strip() != 'Ok.':
                try: resultado = json.loads(response)
                except (ValueError, TypeError): resultado = {}
                if not isinstance(resultado, dict) or resultado.get('failure_count', 0) != 0 or resultado.get('success_count', 0) + resultado.get('pending_count', 0) < 1:
                    raise RuntimeError('qBittorrent recusou o pedido: '+response)
            return self.reply(200,json.dumps({'ok':True}),'application/json')
        except Exception as e: return self.reply(500,json.dumps({'erro':str(e)}),'application/json; charset=utf-8')

def origens_revisao(grupo):
    torrents={'Planeta Filmes':'planeta','BaixeTorrent':'baixe','AnimesTorrents':'anime','Torrent Filmes HD':'torrenthd','ApacheTorrents':'apache'}
    alvos={}
    for item in grupo:
        fonte=item.get('fonte')
        if item.get('redecanais_pagina'):alvos[item['redecanais_pagina']]='redecanais'
        elif not item.get('direto') and fonte in torrents:alvos[item['pagina']]=torrents[fonte]
        elif item.get('animefire_titulo'):alvos[item['pagina']]='animefire'
        elif item.get('filmeflix_titulo'):alvos[item['pagina']]='filmeflix'
        elif item.get('embedy_serie') or item.get('embedy_url'):alvos[item['pagina']]='embedy'
    if 'redecanais' not in alvos.values():
        tipo=next((catalogo_grupos.tipo(x) for x in grupo if catalogo_grupos.tipo(x)), '')
        if tipo=='tv':
            nomes={catalogo_grupos.normal(catalogo_grupos.nome_base(x['nome'])) for x in grupo}
            with tmdb_dados.LOCK:
                for item in grupo:
                    info=tmdb_dados.CACHE.get(item['pagina'],{})
                    nomes.update(catalogo_grupos.normal(catalogo_grupos.nome_base(info.get(k) or ''))
                                 for k in ('titulo','titulo_original'))
            with coletar_redecanais.db() as db:
                candidatos=[url for url,nome in db.execute("SELECT url,nome FROM titulos WHERE tipo='tv'")
                            if catalogo_grupos.normal(catalogo_grupos.nome_base(redecanais_metadados.limpar_nome(nome))) in nomes]
                if not candidatos:
                    for nome in sorted(nomes-{''}):
                        if len(nome)<4:continue
                        url=coletar_redecanais.BASE+'serie/'+nome.replace(' ','-')+'/'
                        row=db.execute("SELECT url FROM fila WHERE tipo='tv' AND url IN (?,?)",(url,url.rstrip('/'))).fetchone()
                        if row:candidatos.append(row[0])
            if len(candidatos)==1:alvos[candidatos[0]]='redecanais'
    return alvos


def estado_revisao(resultados):
    ativos={'pendente','verificando'}
    estados={d['estado'] for _,d in resultados}
    mensagens=[f"{importacoes.FONTES.get(f,f)}: {d['mensagem']}" for f,d in resultados
               if d['estado']!='inexistente']
    estado='verificando' if estados&ativos else ('erro' if estados=={'erro'} else 'concluida')
    return {'estado':estado,'mensagem':' · '.join(mensagens)}


def gatilhos_importacao():
    return {'planeta':VERIFICAR_NOVIDADES,'baixe':VERIFICAR_BAIXE,'anime':VERIFICAR_ANIME,
            'torrenthd':VERIFICAR_TORRENTHD,'apache':VERIFICAR_APACHE,'filmeflix':VERIFICAR_FILMEFLIX,
            'animefire':VERIFICAR_ANIMEFIRE,'redecanais':VERIFICAR_REDECANAIS,'embedy':VERIFICAR_EMBEDY}


def controle_importacao(fonte,status=None,pausas=None):
    if fonte=='redecanais':
        estado=dict(status or coletar_redecanais.estado_importacao())
    else:
        if status is None:
            with ESTADO_ATUALIZACAO_LOCK:status=ESTADO_ATUALIZACAO.get(fonte)
        if fonte=='embedy' and status is None:status=coletar_embedyplayer.estado()
        estado=dict(status or {'estado':'pronto','mensagem':'Pronto para processar páginas na fila.'})
        if fonte=='apache' and estado['estado']=='aguardando_importacao':
            with closing(sqlite3.connect(DB,timeout=5)) as db:
                estado['mensagem']=coletar_apachetorrents.progresso(db)
        pausa=fonte in (importacoes.pausadas() if pausas is None else pausas)
        estado['pausada']=pausa
        if pausa:
            estado.update(estado='pausada',mensagem='Pausa solicitada. A página em andamento pode terminar.')
    estado.update(id=fonte,nome=importacoes.FONTES[fonte])
    return estado


def retomar_importador(fonte):
    if fonte=='filmeflix':
        iniciar_importacao_filmeflix()
        iniciar_indexacao_players_filmeflix()
        return
    if fonte=='apache':
        iniciar_importacao_apache()
        return
    if fonte=='torrenthd':
        iniciar_importacao_torrenthd()
        return
    if fonte=='pendentes':
        retomar_reimportacao_pendente()
        return
    trabalhos={
        'planeta':(DB,'paginas','concluida=0','coletar_torrents.py','importacao.log'),
        'baixe':(DB,'baixe_fila','concluida=0','coletar_baixetorrent.py','importacao_baixetorrent.log'),
        'anime':(DB,'anime_fila','concluida=0','coletar_animestorrents.py','importacao_animestorrents.log'),
        'animefire':(animefire_direto.catalogo.DB,'titulos',"estado IN ('pendente','erro')",'indexar_animefire.py','indexacao_animefire.log'),
    }
    if fonte not in trabalhos:
        return
    banco,tabela,filtro,script,log=trabalhos[fonte]
    if not banco.is_file():
        return
    with closing(sqlite3.connect(banco.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        tabelas={t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        pendente=tabela in tabelas and db.execute(f'SELECT 1 FROM {tabela} WHERE {filtro} LIMIT 1').fetchone()
        mapa={'planeta':'mapas','baixe':'baixe_mapas','anime':'anime_mapas'}.get(fonte)
        if not pendente and mapa in tabelas:
            pendente=db.execute(f'SELECT 1 FROM {mapa} WHERE concluido=0 LIMIT 1').fetchone()
    if pendente:
        iniciar_importador(script,log)


def iniciar_importador(script,log):
    import subprocess,sys
    exe=Path(sys.executable)
    if exe.name.lower()=='pythonw.exe':exe=exe.with_name('python.exe')
    with (PASTA/log).open('ab') as saida:
        subprocess.Popen([str(exe),'-u',str(PASTA/script)],cwd=str(PASTA),
                         stdin=subprocess.DEVNULL,stdout=saida,stderr=saida,close_fds=True,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def iniciar_importacao_filmeflix():
    if coletar_filmeflix.pronto():return
    import subprocess,sys
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe':executable=executable.with_name('python.exe')
    with (PASTA/'importacao_filmeflix.log').open('ab') as out, (PASTA/'importacao_filmeflix_erros.log').open('ab') as err:
        subprocess.Popen([str(executable),'-u',str(PASTA/'coletar_filmeflix.py')],cwd=str(PASTA),stdout=out,stderr=err,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)

def iniciar_importacao_apache():
    if importacoes.pausada('apache'):
        return
    with closing(sqlite3.connect(DB, timeout=15)) as db:
        if coletar_apachetorrents.pronto(db):
            return
    iniciar_importador('coletar_apachetorrents.py','importacao_apachetorrents.log')


def iniciar_importacao_torrenthd():
    import subprocess, sys
    with sqlite3.connect(DB, timeout=15) as db:
        if coletar_torrentfilmeshd.pronto(db): return
    executable = Path(sys.executable)
    if executable.name.lower() == 'pythonw.exe': executable = executable.with_name('python.exe')
    with (PASTA/'importacao_torrentfilmeshd.log').open('ab') as out, (PASTA/'importacao_torrentfilmeshd_erros.log').open('ab') as err:
        subprocess.Popen([str(executable), '-u', str(PASTA/'coletar_torrentfilmeshd.py')], cwd=str(PASTA), stdout=out, stderr=err, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0), close_fds=True)

def iniciar_atualizacao_imdb():
    import subprocess,sys
    if not (PASTA/'tmdb_credenciais.dat').exists():return
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe':executable=executable.with_name('python.exe')
    with (PASTA/'atualizacao_imdb.log').open('ab') as out, (PASTA/'atualizacao_imdb_erros.log').open('ab') as err:
        subprocess.Popen([str(executable),'-u',str(PASTA/'atualizar_imdb.py')],cwd=str(PASTA),stdout=out,stderr=err,stdin=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)

def iniciar_indexacao_players_filmeflix():
    import subprocess,sys
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe':executable=executable.with_name('python.exe')
    with (PASTA/'indexacao_players_filmeflix.log').open('ab') as out, (PASTA/'indexacao_players_filmeflix_erros.log').open('ab') as err:
        subprocess.Popen([str(executable),'-u',str(PASTA/'indexar_filmeflix_players.py')],cwd=str(PASTA),stdout=out,stderr=err,stdin=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)

def retomar_reimportacao_pendente():
    import subprocess,sys
    fila=PASTA/'reimportacao_pendentes.sqlite3'
    if not fila.exists():return
    try:
        with sqlite3.connect(fila,timeout=10) as db:
            pendente=db.execute("SELECT 1 FROM fila WHERE estado='pendente' LIMIT 1").fetchone()
    except sqlite3.Error:return
    if not pendente:return
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe':executable=executable.with_name('python.exe')
    with (PASTA/'reimportacao_pendentes.log').open('ab') as out, (PASTA/'reimportacao_pendentes_erros.log').open('ab') as err:
        subprocess.Popen([str(executable),'-u',str(PASTA/'reimportar_pendentes.py')],cwd=str(PASTA),stdout=out,stderr=err,stdin=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)

def main():
    try:
        removidos=player.limpar_cache_legado()
        if removidos:print(f'Cache de vídeo antigo: {removidos} arquivo(s) removido(s).',flush=True)
    except (OSError,sqlite3.Error) as exc:
        print(f'Falha na limpeza do cache de vídeo antigo: {exc}',flush=True)
    subdl_file=PASTA/'subdl_credenciais.dat'
    if subdl_file.exists():subdl_legendas.configurar(dpapi(subdl_file.read_bytes(),False).decode('utf8'))
    animefire_direto.recuperar()
    print('A interface Web do qBittorrent deve estar ativa na porta 8080.')
    cred = PASTA / 'credenciais.dat'
    if cred.exists():
        try: user, password = json.loads(dpapi(cred.read_bytes(), False).decode('utf-8'))
        except Exception as e: print('Não foi possível abrir as credenciais salvas:', e); input('Pressione Enter para sair.'); return
    else:
        user=input('Usuário da interface Web: '); password=getpass.getpass('Senha da interface Web: ')
    try:
        resposta = api('auth/login',{'username':user,'password':password}).strip()
        if resposta not in ('Ok.', ''): raise ValueError('Usuário ou senha incorretos')
        api('app/version')
    except Exception as e:
        print('Não foi possível conectar ao qBittorrent:',e); input('Pressione Enter para sair.'); return
    import socket
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('192.168.0.1',80)); ip=s.getsockname()[0]; s.close()
    server=ThreadingHTTPServer((ip,8765),Handler)
    encerrar_torrserver=None
    try:
        encerrar_torrserver=ts_stream.iniciar_local()
    except (OSError,ValueError,RuntimeError) as exc:
        print(f'Não foi possível iniciar o TorrServer: {exc}',flush=True)
    print('\nAbra no Safari do iPhone, conectado ao mesmo Wi-Fi:')
    print(f'http://{ip}:8765/')
    print('Downloads em:',videos()); print('Mantenha esta janela e o qBittorrent abertos. Ctrl+C encerra o catálogo.')
    tmdb_file = PASTA/'tmdb_credenciais.dat'
    if tmdb_file.exists(): tmdb_dados.iniciar(dpapi(tmdb_file.read_bytes(),False).decode('utf8'))
    iniciar_atualizacao_imdb()
    retomar_reimportacao_pendente()
    threading.Thread(target=assistir_temporario.rotina,daemon=True).start()
    threading.Thread(target=rotina_extracao_automatica,daemon=True).start()
    threading.Thread(target=recuperar_historico_biblioteca,daemon=True).start()
    threading.Thread(target=rotina_atualizacao, args=('planeta', VERIFICAR_NOVIDADES, ENCERRAR_NOVIDADES, atualizar_novidades.verificar, atualizar_novidades.pronto), daemon=True).start()
    threading.Thread(target=rotina_atualizacao, args=('baixe', VERIFICAR_BAIXE, ENCERRAR_NOVIDADES, coletar_baixetorrent.novidades, coletar_baixetorrent.pronto), daemon=True).start()
    threading.Thread(target=rotina_atualizacao, args=('anime', VERIFICAR_ANIME, ENCERRAR_NOVIDADES, coletar_animestorrents.novidades, coletar_animestorrents.pronto), daemon=True).start()
    iniciar_importacao_apache()
    threading.Thread(target=rotina_atualizacao,args=('apache',VERIFICAR_APACHE,ENCERRAR_NOVIDADES,coletar_apachetorrents.novidades,coletar_apachetorrents.pronto),daemon=True).start()
    iniciar_importacao_torrenthd()
    threading.Thread(target=rotina_atualizacao, args=('torrenthd', VERIFICAR_TORRENTHD, ENCERRAR_NOVIDADES, coletar_torrentfilmeshd.novidades, coletar_torrentfilmeshd.pronto), daemon=True).start()
    iniciar_importacao_filmeflix()
    iniciar_indexacao_players_filmeflix()
    threading.Thread(target=rotina_atualizacao, args=('filmeflix', VERIFICAR_FILMEFLIX, ENCERRAR_NOVIDADES, coletar_filmeflix.novidades, lambda db: coletar_filmeflix.pronto()), daemon=True).start()
    threading.Thread(target=rotina_animefire,daemon=True).start()
    threading.Thread(target=coletar_redecanais.rotina,args=(VERIFICAR_REDECANAIS,ENCERRAR_NOVIDADES),daemon=True).start()
    threading.Thread(target=coletar_embedyplayer.rotina,args=(VERIFICAR_EMBEDY,ENCERRAR_NOVIDADES),daemon=True).start()
    threading.Thread(target=validar_redecanais.rotina,args=(ENCERRAR_NOVIDADES,),daemon=True).start()
    for fontes in (tuple(revisar_versoes.LOCKS),('redecanais',),('animefire','filmeflix','embedy')):
        threading.Thread(target=revisar_versoes.rotina_individual,args=(ENCERRAR_NOVIDADES,fontes),daemon=True).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        ENCERRAR_NOVIDADES.set(); VERIFICAR_NOVIDADES.set(); VERIFICAR_BAIXE.set(); VERIFICAR_ANIME.set(); VERIFICAR_TORRENTHD.set(); VERIFICAR_APACHE.set(); VERIFICAR_FILMEFLIX.set(); VERIFICAR_ANIMEFIRE.set(); VERIFICAR_REDECANAIS.set(); VERIFICAR_EMBEDY.set()
        if encerrar_torrserver:encerrar_torrserver()

if __name__=='__main__': main()
