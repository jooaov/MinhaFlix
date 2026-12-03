import shutil, time
import base64, ctypes, getpass, hashlib, hmac, http.cookiejar, json, os, re, secrets, sqlite3, threading, urllib.parse, urllib.request, urllib.error, mimetypes
from ctypes import wintypes
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import atualizar_novidades
import coletar_baixetorrent
import coletar_animestorrents
import atualizar_animefire
import extrair_arquivos
import player
import torrent_stream
import torrent_seeds
import torrent_hls
import revisar_versoes
import tmdb_dados
import imdb_dados
import assistir_temporario
import animefire_direto

PASTA = Path(__file__).resolve().parent
DB = PASTA / 'progresso_torrents.sqlite3'
QBIT = 'http://127.0.0.1:8080'
TOKEN = os.environ.get('CATALOGO_TOKEN') or secrets.token_urlsafe(24)
LOCK = threading.Lock()
VERIFICAR_NOVIDADES = threading.Event()
VERIFICAR_BAIXE = threading.Event()
VERIFICAR_ANIME = threading.Event()
VERIFICAR_ANIMEFIRE = threading.Event()
ENCERRAR_NOVIDADES = threading.Event()
ESTADO_ATUALIZACAO = {'planeta': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'baixe': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'anime': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}, 'animefire': {'estado':'aguardando', 'mensagem':'Aguardando verificação'}}
ESTADO_ATUALIZACAO_LOCK = threading.Lock()

def rotina_atualizacao(nome, trigger, stop, verificar, pronto):
    while not stop.is_set():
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
    while not ENCERRAR_NOVIDADES.is_set():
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
        if key == 'tr' and not urllib.parse.urlsplit(value).scheme:
            m = re.fullmatch(r'(udp|https?)([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})([0-9]{1,5})(announce)?', value)
            if m:
                scheme, host, port, path = m.groups()
                value = f'{scheme}://{host}:{port}' + ('/announce' if path else '')
        fixed.append((key, value))
    return 'magnet:?' + urllib.parse.urlencode(fixed)

def episodio(rotulo, versao):
    m = re.search(r'(?i)\bS\d{1,2}E(\d{1,3})(?:-(?:E)?(\d{1,3})(?!\d))?', versao or '')
    if m:
        return 'Episódios ' + m.group(1) + '–' + m.group(2) if m.group(2) else 'Episódio ' + m.group(1)
    m = re.search(r'(?i)epis[oó]dios?\s*\d+(?:\s*[-–a]\s*\d+)?(?:\s+final)?', rotulo or '')
    if m:return m.group(0)
    m = re.search(r'(?i)\bep\.?\s*(\d{1,3})(?:\s*[-–]\s*(?:ep\.?\s*)?(\d{1,3}))?', rotulo or '')
    if m:return 'Episódios '+m.group(1)+'–'+m.group(2) if m.group(2) else 'Episódio '+m.group(1)
    return ''

STREAMS = {}
STREAMS_LOCK = threading.Lock()

def preparar_streams(torrent, item, permitir_mkv=False):
    h=torrent.get('hash','').lower()
    if not re.fullmatch('[0-9a-f]{40}',h):return []
    if torrent.get('progress',0)>=1 and not permitir_mkv:return []
    if torrent.get('progress',0)<1 and not torrent.get('seq_dl',False):return []
    query=urllib.parse.urlencode({'hash':h})
    with LOCK:
        files=json.loads(api('torrents/files?'+query))
        props=json.loads(api('torrents/properties?'+query))
        states=json.loads(api('torrents/pieceStates?'+query))
    piece=props.get('piece_size',0)
    if not isinstance(files,list) or not isinstance(states,list) or not isinstance(piece,int) or piece<=0:return []
    offset=0;result=[]
    mkvs=sum(1 for f in files if str(f.get('name','')).lower().endswith('.mkv') and f.get('priority',0))
    for n,f in enumerate(files):
        size=f.get('size',0); current=offset;offset+=size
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
            with player.LOCK:player.VIDEOS[vid]={'hash':h,'path':path,'base':base,'original':str(base/rel)}
            with closing(player.db()) as conn:
                row=conn.execute('SELECT posicao,duracao,atualizado FROM historico WHERE id=?',(vid,)).fetchone()
            hist={'posicao':row[0],'duracao':row[1],'atualizado':row[2]} if row else None
            if extensao=='.mkv':
                info['ready']=ready;info['idioma']=item.get('idioma','')
                torrent_hls.iniciar(vid,info)
                if not torrent_hls.pronto(vid,(hist or {}).get('posicao',0)):continue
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

def itens():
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
    result = []
    for page, link, titulo, imagem, grupo, qualidade, formato, tamanho, indice in rows:
        u = urllib.parse.urlparse(link); q = urllib.parse.parse_qs(u.query)
        name = titulo or q.get('dn', [''])[0] or urllib.parse.unquote(urllib.parse.urlparse(page).path.strip('/').replace('-', ' ')).title()
        hash_ = ''
        for xt in q.get('xt', []):
            if xt.lower().startswith('urn:btih:'):
                hash_ = xt[9:].lower()
                if len(hash_) == 32:
                    try: hash_ = base64.b32decode(hash_.upper()).hex()
                    except ValueError: hash_ = ''
        result.append({'id':hashlib.sha256((page+'\n'+link+'\n'+grupo+'\n'+indice).encode()).hexdigest(), 'nome':name, 'idioma':{'dual_audio':'Dual áudio','dublado':'Dublado','legendado':'Legendado','nacional':'Nacional'}.get(grupo, grupo.replace('_',' ').title()), 'qualidade':qualidade, 'formato':formato, 'episodio':episodio(formato, q.get('dn',[''])[0]), 'tamanho':tamanho, 'pagina':page, 'fonte':({'www.baixetorrent.org':'BaixeTorrent','www.animestorrents.com':'AnimesTorrents'}.get(urllib.parse.urlparse(page).hostname,'Planeta Filmes')), 'imagem':imagem, 'versao':q.get('dn', [''])[0], 'hash':hash_, 'link':link})
    result.extend(animefire_direto.listar())
    return imdb_dados.aplicar(tmdb_dados.enriquecer(result))

CATALOGO_WEB_LOCK=threading.Lock()
CATALOGO_WEB_SNAPSHOTS={}

def catalogo_web_snapshot(termo,genero,ordem):
    entries=itens();groups={};fontes={};generos={}
    for x in entries:
        key=x['nome'].strip().casefold();fontes.setdefault(key,set()).add(x['fonte'])
        for gid,nome in zip(x.get('genero_ids') or [],x.get('generos') or []):generos[str(gid)]=nome
        page=x.get('pagina') or x['nome']
        groups.setdefault(page,[]).append({k:v for k,v in x.items() if k!='link'})
    cards=[]
    for page,versions in groups.items():
        x=versions[0]
        if termo and termo not in x['nome'].casefold():continue
        if genero and not any(str(i)==genero for i in x.get('genero_ids') or []):continue
        cards.append({'versoes':versions,'repetido':len(fontes[x['nome'].strip().casefold()])>1})
    cards.sort(key=lambda c:(c['versoes'][0]['nome'].casefold(),c['versoes'][0]['fonte'],c['versoes'][0]['pagina']))
    if ordem=='nota':cards.sort(key=lambda c:(c['versoes'][0].get('nota') is not None,c['versoes'][0].get('nota') or 0),reverse=True)
    elif ordem=='data':cards.sort(key=lambda c:c['versoes'][0].get('data') or '',reverse=True)
    token=secrets.token_urlsafe(18);now=time.monotonic()
    with CATALOGO_WEB_LOCK:
        for k in [k for k,v in CATALOGO_WEB_SNAPSHOTS.items() if v['expira']<now]:CATALOGO_WEB_SNAPSHOTS.pop(k,None)
        if len(CATALOGO_WEB_SNAPSHOTS)>=32:CATALOGO_WEB_SNAPSHOTS.pop(min(CATALOGO_WEB_SNAPSHOTS,key=lambda k:CATALOGO_WEB_SNAPSHOTS[k]['expira']))
        CATALOGO_WEB_SNAPSHOTS[token]={'cards':cards,'generos':generos,'expira':now+600}
    return token

def catalogo_web_pagina(token,offset):
    with CATALOGO_WEB_LOCK:
        snap=CATALOGO_WEB_SNAPSHOTS.get(token)
        if not snap or snap['expira']<time.monotonic():raise ValueError('A lista expirou; atualize o catálogo.')
        snap['expira']=time.monotonic()+600
        cards=snap['cards'];end=min(offset+48,len(cards))
        return {'token':token,'cards':cards[offset:end],'proximo':end if end<len(cards) else None,'total':len(cards),'generos':snap['generos'] if offset==0 else {}}

PAGE = r'''<!doctype html><html lang="pt-br"><meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8"><title>Meus torrents</title><style>
*{box-sizing:border-box}body{margin:0;background:#101116;color:#f5f5f6;font:16px system-ui}header{padding:24px 20px;background:#191b23;position:sticky;top:0;z-index:1}h1{margin:0 0 12px;font-size:25px}h1 span{color:#ed334e}input{width:100%;border:1px solid #444;background:#252833;color:white;padding:13px;border-radius:9px;font-size:16px}main{padding:18px;max-width:1100px;margin:auto}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:12px}.card{background:#252833;border:1px solid #343743;border-radius:12px;overflow:hidden;display:flex;flex-direction:column}.art{height:auto;aspect-ratio:2/3;background:linear-gradient(130deg,#d82140,#402637 65%,#1c1f31);display:flex;align-items:center;justify-content:center;font-size:32px}.art img{width:100%;height:100%;object-fit:cover}.content{padding:12px;display:flex;flex-direction:column;gap:10px;flex:1}.name{font-weight:700;overflow-wrap:anywhere}.status{font-size:13px;color:#bbb}button{background:#e32d49;color:white;border:0;border-radius:7px;padding:10px;font-weight:700;margin-top:auto}button:disabled{opacity:.55}#msg{color:#ffbf83;margin:8px 0 16px}progress{width:100%;height:7px;accent-color:#e32d49}small{color:#aaa}.tabs{display:flex;gap:8px;margin:12px 0}.tabs button{background:#343743;margin:0}.tabs button.ativo{background:#e32d49}.acoes{display:flex;gap:6px;flex-wrap:wrap}.acoes button{margin:0;flex:1}.acoes .excluir{background:#813041}dialog{background:#252833;color:white;border:1px solid #555;border-radius:12px;width:min(92vw,480px);max-height:80vh}dialog::backdrop{background:#000b}dialog h2{font-size:20px;margin:0 0 16px}.opcao{display:block;width:100%;text-align:left;margin:8px 0;background:#393c49}.fechar{background:#555;margin-top:12px}.arquivo{overflow-wrap:anywhere;border-bottom:1px solid #555;padding:10px 0}.elenco{display:flex;gap:12px;overflow-x:auto;padding:8px 0}.ator{width:105px;flex:0 0 105px;font-size:13px}.ator img{width:100px;height:140px;object-fit:cover;border-radius:8px;background:#343743}.ator small{display:block}.detalhe-capa{width:115px;float:left;margin:0 15px 8px 0;border-radius:8px}.filtros{display:flex;gap:12px;margin-top:10px}.filtros select{background:#252833;color:white;padding:8px;border:1px solid #555;border-radius:5px}.ep-info{clear:both;border-top:1px solid #555;padding:10px 0}.ep-info img{width:140px;max-width:40%;border-radius:6px;float:left;margin-right:10px}footer{padding:20px;color:#aaa;font-size:12px}footer a{color:#87c9e7}</style>
<header><h1><span>▶</span> Meus torrents</h1><nav class="tabs"><button id="aba-catalogo" class="ativo">Catálogo</button><button id="aba-downloads">Downloads</button><button id="aba-biblioteca">Assistir</button></nav><button id="atualizar-repositorio" type="button">Atualizar repositório</button><p><small id="espaco-livre" role="status"></small><br><small id="estado-repositorio" role="status"></small><br><small id="estado-titulo" role="status"></small></p><input id="busca" placeholder="Buscar título..." autocomplete="off"><div class="filtros"><label>Ordenar <select id="ordenar"><option value="nome">Nome</option><option value="nota">Nota IMDb</option><option value="data">Lançamento</option></select></label><label>Gênero <select id="genero"><option value="">Todos</option></select></label></div></header><main><div id="msg"></div><p><small id="total">Carregando...</small></p><div class="grid" id="lista"></div><div id="sentinela-catalogo" style="height:1px"></div><p id="estado-carregamento" role="status"></p><button id="carregar-mais" type="button" hidden>Carregar mais</button></main><footer><a href="https://www.themoviedb.org/"><img src="/tmdb-logo.svg" alt="TMDB" style="width:80px;height:auto;vertical-align:middle"></a> · This product uses the TMDB API but is not endorsed or certified by TMDB.</footer><dialog id="modal"><h2 id="modal-titulo"></h2><div id="opcoes"></div><button class="fechar" id="fechar">Fechar</button></dialog><dialog id="player-modal"><h2 id="player-titulo"></h2><p id="player-info"></p><video id="video" controls playsinline preload="metadata" style="width:100%;background:black"></video><button id="player-fechar" class="fechar">Fechar player</button></dialog><script src="/hls.min.js"></script><script>
let itens=[], downloads={}, streams={}, biblioteca=[], aba='catalogo'; const lista=document.querySelector('#lista'), msg=document.querySelector('#msg');
function generosLista(){let sel=document.querySelector('#genero'),anterior=sel.value,map=new Map();for(let x of itens){(x.genero_ids||[]).forEach((id,i)=>map.set(String(id),(x.generos||[])[i]||String(id)))}let op=[...map.entries()].sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));sel.replaceChildren(new Option('Todos',''));for(let [id,nome] of op)sel.add(new Option(nome,id));sel.value=anterior}function ordenarGrupos(grupos){let o=document.querySelector('#ordenar').value;grupos.sort((a,b)=>{let x=a[0],y=b[0];if(o==='nota'){if(x.nota==null||y.nota==null){if(x.nota!=null)return -1;if(y.nota!=null)return 1}else if(x.nota!==y.nota)return y.nota-x.nota}if(o==='data'){if(!x.data||!y.data){if(x.data)return -1;if(y.data)return 1}else if(x.data!==y.data)return y.data.localeCompare(x.data)}return (x.nome||x.titulo).localeCompare(y.nome||y.titulo,'pt-BR')});return grupos}
async function atualizar(){if(aba==='catalogo'){try{let r=await fetch('/api/catalogo-status');if(r.ok)downloads=await r.json()}catch(e){}return}try{let r=await fetch('/api/lista');if(!r.ok)throw Error(await r.text());let d=await r.json();itens=d.itens;downloads=d.downloads;streams=d.streams||{};generosLista();msg.textContent='';render()}catch(e){msg.textContent='Não foi possível atualizar: '+e.message}}
async function atualizarEspaco(){try{let r=await fetch('/api/espaco');if(!r.ok)throw Error();let d=await r.json();let g=n=>(n/1073741824).toFixed(1);document.querySelector('#espaco-livre').textContent='Servidor ('+d.servidor.caminho+'): '+g(d.servidor.livre)+' GB livres · Vídeos ('+d.videos.caminho+'): '+g(d.videos.livre)+' GB livres'}catch(e){document.querySelector('#espaco-livre').textContent='Espaço livre indisponível'}}atualizarEspaco();setInterval(atualizarEspaco,60000);
async function estadoRepositorio(){try{let r=await fetch('/api/atualizacao');if(!r.ok)throw Error(await r.text());let d=await r.json();document.querySelector('#estado-repositorio').textContent='Planeta: '+d.planeta.mensagem+' · BaixeTorrent: '+d.baixe.mensagem+' · AnimesTorrents: '+d.anime.mensagem+' · AnimeFire: '+d.animefire.mensagem}catch(e){document.querySelector('#estado-repositorio').textContent='Não foi possível consultar atualização: '+e.message}}
document.querySelector('#atualizar-repositorio').onclick=async()=>{try{let r=await fetch('/api/atualizar-repositorio',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});if(!r.ok)throw Error(await r.text());await estadoRepositorio()}catch(e){document.querySelector('#estado-repositorio').textContent='Erro: '+e.message}};estadoRepositorio();setInterval(estadoRepositorio,5000);
function mudarAba(nome){if(nome!==aba){geracaoCatalogo++;if(controladorCatalogo)controladorCatalogo.abort();botaoMais.hidden=true;estadoCarga.textContent=''}aba=nome;document.querySelector('#aba-catalogo').classList.toggle('ativo',nome==='catalogo');document.querySelector('#aba-downloads').classList.toggle('ativo',nome==='downloads');document.querySelector('#aba-biblioteca').classList.toggle('ativo',nome==='biblioteca');if(nome==='biblioteca')carregarBiblioteca();else if(nome==='downloads')atualizar();else iniciarCatalogo()}
document.querySelector('#aba-biblioteca').onclick=()=>mudarAba('biblioteca');document.querySelector('#aba-catalogo').onclick=()=>mudarAba('catalogo');document.querySelector('#aba-downloads').onclick=()=>mudarAba('downloads');
function estado(t){let st=t.state||'';if(st.startsWith('stopped')||st.startsWith('paused'))return 'Pausado';if(st==='metaDL'||st==='forcedMetaDL')return 'Buscando metadados';if(st.toLowerCase().includes('error')||st==='missingFiles')return 'Erro no download';if(t.progress>=1)return 'Concluído';if(st.toLowerCase().includes('stalled'))return 'Aguardando fontes';return 'Em andamento'}
async function acao(item,tipo,botao){if(tipo==='excluir'&&!confirm('Excluir este download e apagar os arquivos baixados do PC? Esta ação pode ser irreversível.'))return;botao.disabled=true;try{let r=await fetch('/api/controle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({hash:item.hash,acao:tipo})});let d=await r.json();if(!r.ok)throw Error(d.erro||'Falha no qBittorrent');await atualizar()}catch(e){alert(e.message);botao.disabled=false}}
const modal=document.querySelector('#modal');document.querySelector('#fechar').onclick=()=>modal.close();
function descricao(item){return [item.episodio,item.fonte,item.idioma,item.qualidade,(item.formato && !item.episodio ? item.formato : ''),item.tamanho].filter(Boolean).join(' · ')||item.versao||'Versão disponível'}
async function baixar(item,botao){botao.disabled=true;try{let r=await fetch('/api/baixar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:item.id})});let data=await r.json();if(!r.ok)throw Error(data.erro);if(modal.open)modal.close();await atualizar();if(aba==='catalogo'){botao.textContent='Já adicionado';botao.disabled=true}}catch(e){alert(e.message);botao.disabled=false}}
async function revisarTitulo(item,botao){let aviso=document.querySelector('#estado-titulo');botao.disabled=true;try{let d=await pedido('/api/revisar-titulo',{pagina:item.pagina});aviso.textContent=item.nome+': '+d.mensagem;botao.disabled=false;let timer=setInterval(async()=>{try{let s=await pedido('/api/status-titulo',{pagina:item.pagina});aviso.textContent=item.nome+': '+s.mensagem;if(s.estado==='concluida'){clearInterval(timer);await atualizar()}}catch(e){clearInterval(timer);aviso.textContent='Erro: '+e.message}},5000)}catch(e){botao.disabled=false;aviso.textContent='Erro: '+e.message}}

async function detalhes(item){document.querySelector('#modal-titulo').textContent=item.nome||item.titulo;let box=document.querySelector('#opcoes');box.replaceChildren();let estado=document.createElement('p');estado.textContent='Carregando informações...';box.append(estado);if(!modal.open)modal.showModal();let pagina=item.pagina;async function carregar(){try{let r=await fetch('/api/tmdb?url='+encodeURIComponent(pagina));let d=await r.json();if(!modal.open||document.querySelector('#modal-titulo').textContent!==(item.nome||item.titulo))return;if(d.estado==='pendente'){estado.textContent='Buscando informações no TMDB...';setTimeout(carregar,3000);return}box.replaceChildren();if(d.estado!=='pronto'){estado.textContent='Informações não encontradas no TMDB.';box.append(estado);return}if(d.imagem){let capa=document.createElement('img');capa.className='detalhe-capa';capa.src=d.imagem;capa.alt='';box.append(capa)}let meta=document.createElement('p');meta.textContent=[d.nota!=null?'IMDb ★ '+Number(d.nota).toFixed(1)+(d.imdb_votos!=null?' ('+Number(d.imdb_votos).toLocaleString('pt-BR')+' votos)':''):'IMDb: sem nota disponível',d.duracao?d.duracao+' min':'',(d.generos||[]).join(', '),d.data||''].filter(Boolean).join(' · ');box.append(meta);let sin=document.createElement('p');sin.textContent=d.sinopse||'Sinopse não disponível.';box.append(sin);let clear=document.createElement('div');clear.style.clear='both';box.append(clear);if(d.episodios&&d.episodios.length){let h=document.createElement('h3');h.textContent='Episódios';box.append(h);let aviso=document.createElement('small');aviso.textContent='Informações do TMDB; os episódios podem não estar baixados.';box.append(aviso);for(let ep of d.episodios){let div=document.createElement('div');div.className='ep-info';if(ep.imagem){let img=document.createElement('img');img.src=ep.imagem;img.loading='lazy';img.alt='';div.append(img)}let nome=document.createElement('strong');nome.textContent='Episódio '+ep.numero+' — '+(ep.nome||'');div.append(nome);let sin=document.createElement('p');sin.textContent=ep.sinopse||'Sinopse indisponível.';div.append(sin);box.append(div)}}if(d.elenco&&d.elenco.length){let h=document.createElement('h3');h.textContent='Elenco';box.append(h);let galeria=document.createElement('div');galeria.className='elenco';for(let a of d.elenco){let bloco=document.createElement('div');bloco.className='ator';if(a.imagem){let foto=document.createElement('img');foto.src=a.imagem;foto.loading='lazy';foto.alt='';bloco.append(foto)}let nome=document.createElement('strong');nome.textContent=a.nome;bloco.append(nome);let papel=document.createElement('small');papel.textContent=a.personagem;bloco.append(papel);galeria.append(bloco)}box.append(galeria)}let cred=document.createElement('small');cred.textContent='Dados e imagens: TMDB';box.append(cred)}catch(e){estado.textContent='Não foi possível carregar os detalhes.'}}carregar()}
async function escolherAnimeFire(item,modo='baixar'){try{let r=await fetch('/api/animefire/episodios?url='+encodeURIComponent(item.pagina));if(!r.ok)throw Error('Falha ao carregar episódios');let op=await r.json();if(!op.length){alert('Nenhum episódio disponível neste título.');return}escolher(op,modo)}catch(e){alert(e.message)}}
function escolher(variantes,modo='baixar'){document.querySelector('#modal-titulo').textContent=variantes[0].nome;let box=document.querySelector('#opcoes');box.replaceChildren();let magneticos=[];for(let item of variantes){let botao=document.createElement('button');botao.className='opcao';let existente=!!downloads[item.hash];let label=descricao(item)+(existente?' · Já adicionado':'');botao.textContent=label;botao.disabled=modo==='baixar'&&existente;botao.onclick=()=>modo==='assistir'?assistirAgora(item):baixar(item,botao);box.append(botao);if(item.hash&&!item.direto){botao.textContent=label+' · Seeds: consultando';magneticos.push({item,botao,label})}}if(!modal.open)modal.showModal();if(magneticos.length)buscarSeeds(variantes[0].pagina,magneticos,box)}
async function buscarSeeds(pagina,opcoes,box){let tentativas=0;while(modal.open&&box===document.querySelector('#opcoes')&&opcoes.some(x=>x.botao.isConnected)&&tentativas++<12){try{let r=await fetch('/api/seeds?url='+encodeURIComponent(pagina));if(!r.ok)throw Error();let dados=await r.json(),pending=false;for(let x of opcoes){let d=dados[x.item.hash];if(!d||d.estado==='indisponivel')x.botao.textContent=x.label+' · Seeds: indisponível';else if(d.estado==='consultando'){x.botao.textContent=x.label+' · Seeds: consultando';pending=true}else x.botao.textContent=x.label+' · Seeds: ~'+d.seeds}if(!pending)return}catch(e){for(let x of opcoes)x.botao.textContent=x.label+' · Seeds: indisponível';return}await new Promise(resolve=>setTimeout(resolve,3000))}for(let x of opcoes)if(x.botao.isConnected&&x.botao.textContent.endsWith('consultando'))x.botao.textContent=x.label+' · Seeds: indisponível'}
async function pedido(url,obj){let r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj)});let data=await r.json();if(!r.ok)throw Error(data.erro||'Erro');return data}
async function mostrarArquivos(item){document.querySelector('#modal-titulo').textContent='Arquivos — '+item.nome;let box=document.querySelector('#opcoes');box.replaceChildren();let aviso=document.createElement('p');aviso.textContent='Carregando arquivos...';box.append(aviso);modal.showModal();try{let dados=await pedido('/api/arquivos',{hash:item.hash});box.replaceChildren();if(!dados.arquivos.length){box.textContent='Nenhum arquivo encontrado.';return}for(let f of dados.arquivos){let linha=document.createElement('div');linha.className='arquivo';let texto=document.createElement('div');texto.textContent=f.nome+' · '+(f.tamanho/1048576).toFixed(1)+' MB';linha.append(texto);if(f.compactado){let botao=document.createElement('button');botao.className='opcao';botao.textContent='Descompactar em pasta com o nome do arquivo';botao.onclick=()=>extrair(item,f,botao);linha.append(botao)}box.append(linha)}}catch(e){aviso.textContent=e.message}}
async function extrair(item,f,botao){if(!confirm('Descompactar "'+f.nome+'" em uma pasta ao lado do arquivo?'))return;botao.disabled=true;try{await pedido('/api/extrair',{hash:item.hash,indice:f.indice});botao.textContent='Extraindo...';let timer=setInterval(async()=>{try{let res=await pedido('/api/extracao',{hash:item.hash,indice:f.indice});if(res.estado==='concluido'||res.estado==='erro'){clearInterval(timer);botao.textContent=res.estado==='concluido'?'Concluído':'Tentar novamente';botao.disabled=res.estado==='concluido';alert(res.mensagem)}}catch(e){clearInterval(timer);botao.disabled=false;botao.textContent='Tentar novamente';alert(e.message)}},2000)}catch(e){botao.disabled=false;alert(e.message)}}
async function carregarBiblioteca(){try{if(!itens.length){let catalogo=await fetch('/api/lista');if(!catalogo.ok)throw Error('Falha ao carregar dados do catálogo');let d=await catalogo.json();itens=d.itens;downloads=d.downloads;streams=d.streams||{};generosLista()}let r=await fetch('/api/biblioteca');if(!r.ok)throw Error(await r.text());biblioteca=await r.json();render()}catch(e){msg.textContent='Erro ao carregar vídeos: '+e.message}}
const playerModal=document.querySelector('#player-modal'),video=document.querySelector('#video');let atual=null,ultimoEnvio=0,hlsPlayer=null,sessaoTemp=null,tempReproduzindo=false;
function finalizarTemp(beacon=false){if(!sessaoTemp)return;let sid=sessaoTemp;sessaoTemp=null;tempReproduzindo=false;let payload={sessao:sid};if(atual&&Number.isFinite(video.currentTime)&&Number.isFinite(video.duration)){payload.id=atual.id;payload.posicao=video.currentTime;payload.duracao=video.duration}let body=JSON.stringify(payload);if(beacon&&navigator.sendBeacon){navigator.sendBeacon('/api/assistir/parar',new Blob([body],{type:'application/json'}))}else fetch('/api/assistir/parar',{method:'POST',headers:{'Content-Type':'application/json'},body,keepalive:true}).catch(()=>{})}
modal.addEventListener('close',()=>{if(sessaoTemp&&!tempReproduzindo)finalizarTemp()});
window.addEventListener('pagehide',()=>finalizarTemp(true));
setInterval(()=>{if(sessaoTemp)pedido('/api/assistir/status',{sessao:sessaoTemp}).catch(()=>{})},30000);
async function assistirAgora(item){if(sessaoTemp){alert('Encerre a reprodução anterior primeiro.');return}document.querySelector('#modal-titulo').textContent='Preparando para assistir';let box=document.querySelector('#opcoes');box.replaceChildren();let aviso=document.createElement('p');aviso.textContent='Baixando para assistir após 100%...';box.append(aviso);if(!modal.open)modal.showModal();try{let started=await pedido('/api/assistir/iniciar',{id:item.id});sessaoTemp=started.sessao;let sid=sessaoTemp;if(!modal.open){finalizarTemp();return}while(sessaoTemp===sid){let r=await pedido('/api/assistir/status',{sessao:sid});if(sessaoTemp!==sid)return;if(r.estado==='erro')throw Error(r.mensagem);if(r.estado==='pronto'&&r.videos.length){if(r.videos.length===1){tempReproduzindo=true;reproduzir(r.videos[0])}else escolherVideos(r.videos);return}aviso.textContent='Preparando para assistir · '+Math.floor((r.progresso||0)*100)+'%'+(r.mensagem?' — '+r.mensagem:'');await new Promise(resolve=>setTimeout(resolve,3000))}}catch(e){if(sessaoTemp)finalizarTemp();aviso.textContent='Não foi possível assistir: '+e.message}}

function salvarPosicao(){if(!atual||!Number.isFinite(video.duration)||!Number.isFinite(video.currentTime))return;fetch('/api/progresso',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:atual.id,posicao:video.currentTime,duracao:video.duration}),keepalive:true}).catch(()=>{})}
video.addEventListener('timeupdate',()=>{if(Date.now()-ultimoEnvio>10000){ultimoEnvio=Date.now();salvarPosicao()}});video.addEventListener('pause',salvarPosicao);video.addEventListener('ended',salvarPosicao);window.addEventListener('pagehide',salvarPosicao);
document.querySelector('#player-fechar').onclick=()=>{salvarPosicao();finalizarTemp();video.pause();if(hlsPlayer){hlsPlayer.destroy();hlsPlayer=null}video.removeAttribute('src');video.load();playerModal.close();if(aba==='biblioteca')carregarBiblioteca()};
async function reproduzir(x){if(modal.open)modal.close();atual=x;document.querySelector('#player-titulo').textContent=x.titulo+(x.episodio?' — '+x.episodio:'');let info=document.querySelector('#player-info');info.textContent='Toque em play para assistir ao arquivo original.';video.removeAttribute('src');video.onloadedmetadata=()=>{let h=x.historico;if(h&&h.posicao>3&&h.posicao<video.duration-10)video.currentTime=h.posicao;if(x.temporario)video.play().then(()=>{info.textContent='Reprodução temporária em andamento.'}).catch(()=>{info.textContent='Toque em play para começar a assistir.'})};video.onerror=()=>{info.textContent='Este navegador não conseguiu reproduzir o arquivo. Você pode escolher Converter para MP4 na biblioteca.'};if(hlsPlayer){hlsPlayer.destroy();hlsPlayer=null}if(x.hls){if(video.canPlayType('application/vnd.apple.mpegurl')){video.src=x.url}else if(window.Hls&&Hls.isSupported()){hlsPlayer=new Hls();hlsPlayer.loadSource(x.url);hlsPlayer.attachMedia(video)}else{info.textContent='Este navegador não suporta a reprodução durante o download.'}}else{video.src='/video/'+x.id}playerModal.showModal();if(!hlsPlayer)video.load()}
async function converterVideo(x,botao){if(!confirm('Converter "'+x.arquivo+'" para MP4 e apagar o original após verificar o resultado? O torrent será pausado e poderá precisar baixar o arquivo novamente se for retomado. Legendas e outras faixas que o MP4 não suporta não serão preservadas.'))return;botao.disabled=true;try{let resultado=await pedido('/api/converter',{id:x.id});botao.textContent='Convertendo e verificando...';let timer=setInterval(async()=>{try{let s=await pedido('/api/conversao',{id:x.id});if(s.estado==='pronto'||s.estado==='erro'){clearInterval(timer);alert(s.mensagem);if(s.estado==='pronto'){if(modal.open)modal.close();await carregarBiblioteca()}else{botao.disabled=false;botao.textContent='Converter para MP4'}}}catch(e){clearInterval(timer);botao.disabled=false;botao.textContent='Converter para MP4';alert(e.message)}},3000)}catch(e){botao.disabled=false;alert(e.message)}}

function escolherVideos(videos){document.querySelector('#modal-titulo').textContent='Escolha um vídeo ou episódio';let box=document.querySelector('#opcoes');box.replaceChildren();for(let x of videos){let linha=document.createElement('div');linha.className='arquivo';let b=document.createElement('button');b.className='opcao';let h=x.historico;b.textContent='▶ '+(x.episodio||x.arquivo)+(h?' · assistido '+Math.floor(h.posicao/60)+' min':'');b.onclick=()=>{if(sessaoTemp)tempReproduzindo=true;reproduzir(x)};let converter=document.createElement('button');converter.className='opcao';converter.textContent='Converter para MP4';converter.onclick=()=>converterVideo(x,converter);linha.append(b);if(x.direto&&h&&h.posicao>3){let inicio=document.createElement('button');inicio.className='opcao';inicio.textContent='Começar do zero';inicio.onclick=()=>{if(sessaoTemp)tempReproduzindo=true;reproduzir({...x,historico:null})};linha.append(inicio)}if(!x.direto)linha.append(converter);box.append(linha)}if(!modal.open)modal.showModal()}

function renderBiblioteca(termo){let porPagina=new Map(itens.map(x=>[x.pagina,x]));let genero=document.querySelector('#genero').value;for(let x of biblioteca){let dados=porPagina.get(x.pagina);if(dados)Object.assign(x,{nota:dados.nota,data:dados.data,genero_ids:dados.genero_ids})}let filtrados=biblioteca.filter(x=>x.titulo.toLocaleLowerCase().includes(termo)&&(!genero||(x.genero_ids||[]).some(id=>String(id)===genero)));let groups=new Map();for(let x of filtrados){let k=x.pagina;if(!groups.has(k))groups.set(k,[]);groups.get(k).push(x)}let ordenados=ordenarGrupos([...groups.values()]);document.querySelector('#total').textContent=ordenados.length+' títulos prontos para assistir';for(let xs of ordenados){let x=xs[0];let card=document.createElement('div');card.className='card';let art=document.createElement('div');art.className='art';if(x.imagem){let img=document.createElement('img');img.src=x.imagem;img.loading='lazy';img.alt='';img.onerror=()=>{img.remove();art.textContent='▶'};art.append(img)}else art.textContent='▶';let body=document.createElement('div');body.className='content';let name=document.createElement('div');name.className='name';name.textContent=x.titulo;let stat=document.createElement('div');stat.className='status';let recentes=xs.filter(v=>v.historico).sort((a,b)=>b.historico.atualizado-a.historico.atualizado);stat.textContent=recentes.length?'Último assistido: '+(recentes[0].episodio||recentes[0].arquivo):xs.length+' vídeo(s) disponível(is)';let b=document.createElement('button');b.textContent='Assistir';b.onclick=()=>escolherVideos(xs);let detalhe=document.createElement('button');detalhe.textContent='Detalhes e elenco';detalhe.onclick=()=>detalhes(x);body.append(name,stat,b,detalhe);card.append(art,body);lista.append(card)}}
function render(){
 if(aba==='catalogo'){iniciarCatalogo();return}let termo=document.querySelector('#busca').value.toLocaleLowerCase();lista.replaceChildren();if(aba==='biblioteca'){renderBiblioteca(termo);return}let fontesPorTitulo=new Map();for(const x of itens){let k=x.nome.trim().toLocaleLowerCase();if(!fontesPorTitulo.has(k))fontesPorTitulo.set(k,new Set());fontesPorTitulo.get(k).add(x.fonte)}
 let genero=document.querySelector('#genero').value;let filtrados=itens.filter(x=>x.nome.toLocaleLowerCase().includes(termo)&&(!genero||(x.genero_ids||[]).some(id=>String(id)===genero)));let grupos=[];
 if(aba==='downloads'){let vistos=new Set();for(let x of filtrados){if(x.hash&&downloads[x.hash]&&!vistos.has(x.hash)){vistos.add(x.hash);grupos.push([x])}}}
 else{let porPagina=new Map();for(let x of filtrados){let chave=x.pagina||x.nome;if(!porPagina.has(chave))porPagina.set(chave,[]);porPagina.get(chave).push(x)}grupos=[...porPagina.values()]}
 ordenarGrupos(grupos);
 document.querySelector('#total').textContent=grupos.length+(aba==='downloads'?' downloads':' títulos encontrados');
 for(let variantes of grupos){let item=variantes[0],t=downloads[item.hash],card=document.createElement('div');card.className='card';let art=document.createElement('div');art.className='art';if(item.imagem){let img=document.createElement('img');img.src=item.imagem;img.loading='lazy';img.alt='';img.onerror=()=>{img.remove();art.textContent='▶'};art.append(img)}else art.textContent='▶';let body=document.createElement('div');body.className='content';let name=document.createElement('div');name.className='name';let repetido=fontesPorTitulo.get(item.nome.trim().toLocaleLowerCase()).size>1;name.textContent=item.nome+(repetido?' ('+item.fonte+')':'');body.append(name);
 let status=document.createElement('div');status.className='status';
 if(aba==='downloads'&&t){status.textContent=estado(t)+' · '+Math.floor(t.progress*100)+'%'+(t.erro?' · '+t.erro:'');body.append(status);let info=document.createElement('small');info.textContent=descricao(item);body.append(info);let p=document.createElement('progress');p.max=1;p.value=t.progress;body.append(p);let grupo=document.createElement('div');grupo.className='acoes';let pausado=(t.state||'').startsWith('stopped')||(t.state||'').startsWith('paused');let b=document.createElement('button');b.textContent=pausado?'Continuar':'Pausar';b.onclick=()=>acao(item,pausado?'continuar':'pausar',b);let del=document.createElement('button');del.className='excluir';del.textContent='Excluir';del.onclick=()=>acao(item,'excluir',del);grupo.append(b,del);body.append(grupo);if(t.progress>=1&&!item.direto){let arquivos=document.createElement('button');arquivos.textContent='Ver arquivos';arquivos.onclick=()=>mostrarArquivos(item);body.append(arquivos)}}
 else{let num=variantes.filter(v=>!!downloads[v.hash]).length;status.textContent=num?num+' versão(ões) adicionada(s)':variantes.length+' versão(ões) disponível(is)';body.append(status);let b=document.createElement('button');b.textContent='Baixar no PC';if(!item.animefire_titulo&&variantes.length===1&&downloads[item.hash]){b.textContent='Já adicionado';b.disabled=true}else b.onclick=()=>item.animefire_titulo?escolherAnimeFire(item):variantes.length===1?baixar(item,b):escolher(variantes);body.append(b);let assistir=document.createElement('button');assistir.textContent='Assistir';assistir.onclick=()=>item.animefire_titulo?escolherAnimeFire(item,'assistir'):variantes.length===1&&item.direto?assistirAgora(item):escolher(variantes,'assistir');body.append(assistir);let detalhe=document.createElement('button');detalhe.textContent='Detalhes e elenco';detalhe.onclick=()=>detalhes(item);body.append(detalhe);let revisar=document.createElement('button');revisar.textContent='Atualizar este título';revisar.onclick=()=>revisarTitulo(item,revisar);body.append(revisar)}card.append(art,body);lista.append(card)}
}
let geracaoCatalogo=0,tokenCatalogo='',proximoCatalogo=0,carregandoCatalogo=false,controladorCatalogo=null,tempoBusca=null;
const sentinela=document.querySelector('#sentinela-catalogo'),estadoCarga=document.querySelector('#estado-carregamento'),botaoMais=document.querySelector('#carregar-mais');
function mostrarGeneros(generos){let sel=document.querySelector('#genero'),old=sel.value;let opts=Object.entries(generos).sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));sel.replaceChildren(new Option('Todos',''));for(let [id,nome] of opts)sel.add(new Option(nome,id));sel.value=old}
function cardCatalogo(grupo){let variantes=grupo.versoes,item=variantes[0],card=document.createElement('div');card.className='card';let art=document.createElement('div');art.className='art';if(item.imagem){let img=document.createElement('img');img.src=item.imagem;img.loading='lazy';img.alt='';img.onerror=()=>{img.remove();art.textContent='▶'};art.append(img)}else art.textContent='▶';let body=document.createElement('div');body.className='content';let name=document.createElement('div');name.className='name';name.textContent=item.nome+(grupo.repetido?' ('+item.fonte+')':'');let status=document.createElement('div');status.className='status';let num=variantes.filter(v=>!!downloads[v.hash]).length;status.textContent=num?num+' versão(ões) adicionada(s)':variantes.length+' versão(ões) disponível(is)';let baixarBtn=document.createElement('button');baixarBtn.textContent='Baixar no PC';if(!item.animefire_titulo&&variantes.length===1&&downloads[item.hash]){baixarBtn.textContent='Já adicionado';baixarBtn.disabled=true}else baixarBtn.onclick=()=>item.animefire_titulo?escolherAnimeFire(item):variantes.length===1&&item.direto?baixar(item,baixarBtn):escolher(variantes);let assistir=document.createElement('button');assistir.textContent='Assistir';assistir.onclick=()=>item.animefire_titulo?escolherAnimeFire(item,'assistir'):variantes.length===1?assistirAgora(item):escolher(variantes,'assistir');let detalhe=document.createElement('button');detalhe.textContent='Detalhes e elenco';detalhe.onclick=()=>detalhes(item);let revisar=document.createElement('button');revisar.textContent='Atualizar este título';revisar.onclick=()=>revisarTitulo(item,revisar);body.append(name,status,baixarBtn,assistir,detalhe,revisar);card.append(art,body);return card}
function iniciarCatalogo(){if(aba!=='catalogo')return;geracaoCatalogo++;if(controladorCatalogo)controladorCatalogo.abort();controladorCatalogo=new AbortController();tokenCatalogo='';proximoCatalogo=0;carregandoCatalogo=false;lista.replaceChildren();botaoMais.hidden=true;estadoCarga.textContent='';document.querySelector('#total').textContent='Carregando...';carregarPaginaCatalogo()}
async function carregarPaginaCatalogo(){if(aba!=='catalogo'||carregandoCatalogo||proximoCatalogo===null)return;let geracao=geracaoCatalogo,offset=proximoCatalogo;carregandoCatalogo=true;botaoMais.hidden=true;estadoCarga.textContent='Carregando títulos...';try{let params=tokenCatalogo?new URLSearchParams({token:tokenCatalogo,offset:String(offset)}):new URLSearchParams({busca:document.querySelector('#busca').value,ordem:document.querySelector('#ordenar').value,genero:document.querySelector('#genero').value});let r=await fetch('/api/catalogo-web?'+params,{signal:controladorCatalogo.signal});let d=await r.json();if(!r.ok)throw Error(d.erro||'Falha ao carregar títulos');if(geracao!==geracaoCatalogo||aba!=='catalogo')return;tokenCatalogo=d.token;proximoCatalogo=d.proximo;if(offset===0)mostrarGeneros(d.generos);let frag=document.createDocumentFragment();for(let card of d.cards)frag.append(cardCatalogo(card));lista.append(frag);document.querySelector('#total').textContent=d.total+' títulos encontrados';estadoCarga.textContent=proximoCatalogo===null?'Fim do catálogo':'';botaoMais.hidden=proximoCatalogo===null;msg.textContent=''}catch(e){if(e.name!=='AbortError'&&geracao===geracaoCatalogo){estadoCarga.textContent='Não foi possível carregar mais títulos: '+e.message;botaoMais.hidden=false;if(e.message.includes('expirou')){tokenCatalogo='';proximoCatalogo=-1}botaoMais.textContent=tokenCatalogo?'Tentar novamente':'Recarregar catálogo'}}finally{if(geracao===geracaoCatalogo){carregandoCatalogo=false;if(proximoCatalogo!==null&&sentinela.getBoundingClientRect().top<innerHeight+500&&!estadoCarga.textContent.startsWith('Não foi'))setTimeout(carregarPaginaCatalogo,0)}}}
const observadorCatalogo=new IntersectionObserver(es=>{if(es.some(e=>e.isIntersecting))carregarPaginaCatalogo()},{rootMargin:'500px'});observadorCatalogo.observe(sentinela);botaoMais.onclick=()=>{if(!tokenCatalogo&&proximoCatalogo!==0)iniciarCatalogo();else carregarPaginaCatalogo()};
document.querySelector('#busca').oninput=()=>{clearTimeout(tempoBusca);if(aba==='catalogo')tempoBusca=setTimeout(iniciarCatalogo,250);else render()};document.querySelector('#ordenar').onchange=render;document.querySelector('#genero').onchange=render;atualizar().finally(iniciarCatalogo);setInterval(()=>{if(aba==='downloads')atualizar();else if(aba==='catalogo')atualizar()},15000);
</script></html>'''

def estados_torrent(h):
    with LOCK:return json.loads(api('torrents/pieceStates?'+urllib.parse.urlencode({'hash':h})))
torrent_hls.configurar(videos=videos,states=estados_torrent)
assistir_temporario.configurar(api=api,q_lock=LOCK,corrigir=corrigir_magnet,streams=preparar_streams,videos=videos,stream_lock=STREAMS_LOCK,stream_mapping=STREAMS,stop_hls=torrent_hls.parar)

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
            VERIFICAR_NOVIDADES.set(); VERIFICAR_BAIXE.set(); VERIFICAR_ANIME.set()
            return self.reply(200,PAGE,'text/html; charset=utf-8')
        if u.path=='/api/espaco':
            try:
                def espaco(path):
                    usage=shutil.disk_usage(path)
                    return {'caminho':str(path),'livre':usage.free,'total':usage.total}
                return self.reply(200,json.dumps({'servidor':espaco(PASTA),'videos':espaco(videos())}),'application/json')
            except Exception as e:return self.reply(500,json.dumps({'erro':str(e)}),'application/json')
        if u.path=='/api/roku/ficha':
            try:
                pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]; entries=itens()
                item=next((x for x in entries if x['pagina']==pagina),None)
                if not item:return self.reply(404,'Título não encontrado')
                nome=item['nome'].strip().casefold()
                relacionados=[x for x in entries if x['nome'].strip().casefold()==nome and not x.get('animefire_titulo') and not x.get('direto')]
                if item.get('fonte')=='AnimeFire':relacionados.extend(animefire_direto.episodios_pagina(pagina))
                else:
                    for x in entries:
                        if x.get('animefire_titulo') and x['nome'].strip().casefold()==nome:relacionados.extend(animefire_direto.episodios_pagina(x['pagina']))
                with LOCK: ts=json.loads(api('torrents/info'))
                torrents={t['hash'].lower():t for t in ts}
                torrents.update(animefire_direto.estado())
                def arquivos(h):
                    with LOCK:return json.loads(api('torrents/files?'+urllib.parse.urlencode({'hash':h})))
                hashes={x['hash'] for x in relacionados if x['hash']}
                biblioteca=player.biblioteca(entries,ts,arquivos)
                biblioteca.extend(animefire_direto.biblioteca(entries,videos(),player))
                vids=[v for v in biblioteca if v['hash'] in hashes]
                versions=[]
                for x in relacionados:
                    v={k:value for k,value in x.items() if k!='link'}
                    t=torrents.get(x['hash'])
                    if t:v['download']={'hash':x['hash'],'progress':t.get('progress',0),'state':t.get('state',''),'direto':bool(x.get('direto'))}
                    versions.append(v)
                tmdb_dados.agendar(pagina,item['nome'],True)
                data={'item':{k:v for k,v in item.items() if k!='link'},'metadata':imdb_dados.metadata(pagina,tmdb_dados.resultado(pagina)),'versoes':versions,'videos':vids}
                return self.reply(200,json.dumps(data,ensure_ascii=False),'application/json; charset=utf-8')
            except Exception as e:return self.reply(500,json.dumps({'erro':str(e)}),'application/json')
        if u.path=='/hls.min.js':
            return self.reply(200,(PASTA/'hls.min.js').read_text(encoding='utf8'),'application/javascript; charset=utf-8')
        if u.path.startswith('/animefire/'):
            return self.servir_animefire(u.path)
        if u.path.startswith('/torrent-hls/'):
            return self.servir_torrent_hls(u.path)
        if u.path=='/api/animefire/episodios':
            pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]
            result=animefire_direto.episodios_pagina(pagina)
            return self.reply(200,json.dumps([{k:v for k,v in x.items() if k!='link'} for x in result],ensure_ascii=False),'application/json; charset=utf-8')
        if u.path=='/tmdb-logo.svg':
            return self.reply(200,(PASTA/'tmdb_logo.svg').read_text(encoding='utf8'),'image/svg+xml; charset=utf-8')
        if u.path=='/api/tmdb':
            pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]
            item=next((x for x in itens() if x['pagina']==pagina),None)
            if not item:return self.reply(404,'Título não encontrado')
            tmdb_dados.agendar(pagina,item['nome'],True)
            return self.reply(200,json.dumps(imdb_dados.metadata(pagina,tmdb_dados.resultado(pagina)),ensure_ascii=False),'application/json; charset=utf-8')
        if u.path=='/api/seeds':
            try:
                pagina=urllib.parse.parse_qs(u.query).get('url',[''])[0]
                entries=itens();item=next((x for x in entries if x['pagina']==pagina),None)
                if not item:return self.reply(404,json.dumps({'erro':'Título não encontrado'}),'application/json; charset=utf-8')
                related=[dict(x,link=corrigir_magnet(x['link'])) for x in entries if x['nome'].strip().casefold()==item['nome'].strip().casefold() and not x.get('direto')]
                return self.reply(200,json.dumps(torrent_seeds.consultar(related),ensure_ascii=False),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path=='/api/catalogo-web':
            try:
                params=urllib.parse.parse_qs(u.query)
                token=params.get('token',[''])[0]
                offset=int(params.get('offset',['0'])[0])
                if offset<0 or offset>1000000:raise ValueError('Página inválida')
                if not token:
                    if offset!=0:raise ValueError('Página inválida')
                    termo=params.get('busca',[''])[0].strip().casefold()[:200]
                    genero=params.get('genero',[''])[0][:30]
                    ordem=params.get('ordem',['nome'])[0]
                    if ordem not in ('nome','nota','data'):raise ValueError('Ordenação inválida')
                    token=catalogo_web_snapshot(termo,genero,ordem)
                return self.reply(200,json.dumps(catalogo_web_pagina(token,offset),ensure_ascii=False),'application/json; charset=utf-8')
            except ValueError as exc:return self.reply(400,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path=='/api/catalogo-status':
            try:
                with LOCK:ts=json.loads(api('torrents/info'))
                downloads={x['hash'].lower():{'progress':x['progress'],'state':x['state']} for x in ts}
                downloads.update(animefire_direto.estado())
                return self.reply(200,json.dumps(downloads),'application/json; charset=utf-8')
            except Exception as exc:return self.reply(500,json.dumps({'erro':str(exc)}),'application/json; charset=utf-8')
        if u.path=='/api/atualizacao':
            with ESTADO_ATUALIZACAO_LOCK: estado = {k:v.copy() for k,v in ESTADO_ATUALIZACAO.items()}
            return self.reply(200,json.dumps(estado),'application/json; charset=utf-8')
        if u.path.startswith('/api/roku/'):
            try:
                params=urllib.parse.parse_qs(u.query); entries=itens()
                if u.path=='/api/roku/catalogo':
                    termo=params.get('busca',[''])[0].casefold().strip(); pagina=max(0,int(params.get('pagina',['0'])[0])); grupos={}
                    for x in entries:
                        if termo and termo not in x['nome'].casefold():continue
                        k=x['pagina']
                        if k not in grupos:grupos[k]={'nome':x['nome'],'pagina':k,'fonte':x['fonte'],'imagem':x['imagem'],'total':0,'nota':x.get('nota'),'data':x.get('data'),'generos':x.get('generos') or [],'genero_ids':x.get('genero_ids') or [],'tipo':x.get('tipo')}
                        grupos[k]['total']+=1
                    cards=list(grupos.values()); genero=params.get('genero',[''])[0]; ordem=params.get('ordem',['nome'])[0]
                    if genero.isdigit():cards=[x for x in cards if int(genero) in x['genero_ids']]
                    cards.sort(key=lambda x:(x['nome'].casefold(),x['fonte']))
                    if ordem=='nota': cards.sort(key=lambda x:(x['nota'] is not None,x['nota'] or 0),reverse=True)
                    elif ordem=='data': cards.sort(key=lambda x:x['data'] or '',reverse=True)
                    data={'itens':cards[pagina*40:(pagina+1)*40],'pagina':pagina,'mais':(pagina+1)*40<len(cards),'total':len(cards)}
                elif u.path=='/api/roku/generos':
                    todos={}
                    for x in entries:
                        for gid,nome in zip(x.get('genero_ids') or [],x.get('generos') or []):todos[str(gid)]=nome
                    data=[{'id':k,'nome':v} for k,v in sorted(todos.items(),key=lambda p:p[1].casefold())]
                elif u.path=='/api/roku/versoes':
                    url=params.get('url',[''])[0];data=[{k:v for k,v in x.items() if k!='link'} for x in entries if x['pagina']==url]
                elif u.path=='/api/roku/downloads':
                    with LOCK:ts=json.loads(api('torrents/info'))
                    ativos={x['hash'].lower():x for x in ts};ativos.update(animefire_direto.estado());data=[];vistos=set()
                    for x in entries:
                        h=x['hash'];t=ativos.get(h)
                        if not h or not t or h in vistos:continue
                        vistos.add(h);data.append({'nome':x['nome'],'hash':h,'episodio':x.get('episodio',''),'imagem':x['imagem'],'fonte':x['fonte'],'progress':t['progress'],'state':t['state'],'direto':bool(x.get('direto'))})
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
            with STREAMS_LOCK: stream=STREAMS.get(vid)
            if stream:return self.servir_stream(stream)
            return self.servir_video(vid)
        if u.path=='/api/lista':
            try:
                entries=itens()
                for x in entries: x.pop('link')
                with LOCK: ts=json.loads(api('torrents/info'))
                stream_por_hash={}
                downloads={x['hash'].lower():{'progress':x['progress'], 'state':x['state']} for x in ts}
                downloads.update(animefire_direto.estado())
                return self.reply(200,json.dumps({'itens':entries,'downloads':downloads,'streams':stream_por_hash,'erro':''}),'application/json; charset=utf-8')
            except Exception as e: return self.reply(500,str(e))
        return self.reply(404,'Não encontrado')
    def servir_torrent_hls(self, caminho):
        match=re.fullmatch(r'/torrent-hls/([0-9a-f]{64})/(playlist\.m3u8|segment-\d{6}\.ts)',caminho)
        if not match:return self.reply(404,'Não encontrado')
        vid,nome=match.groups();path=torrent_hls.servir(vid,nome)
        if not path:return self.reply(404,'Trecho ainda não disponível.')
        try:
            data=path.read_bytes();ctype='application/vnd.apple.mpegurl' if nome.endswith('.m3u8') else 'video/mp2t'
            self.send_response(200);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError,OSError):pass

    def servir_animefire(self, caminho):
        match=re.fullmatch(r'/animefire/([0-9a-f]{40})/(local\.m3u8|init\.mp4|[0-9]{6}\.m4s)',caminho)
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
            ctype={'local.m3u8':'application/vnd.apple.mpegurl','init.mp4':'video/mp4'}.get(nome,'video/iso.segment')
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
        if not self.authorized() or self.path not in ('/api/baixar', '/api/controle', '/api/arquivos', '/api/extrair', '/api/extracao', '/api/converter', '/api/conversao', '/api/progresso', '/api/atualizar-repositorio', '/api/revisar-titulo', '/api/status-titulo', '/api/assistir/iniciar', '/api/assistir/status', '/api/assistir/parar'): return self.reply(403,'Acesso negado')
        if self.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json' or self.headers.get('Origin') != 'http://' + self.headers.get('Host', ''): return self.reply(403,'Origem inválida')
        try:
            if int(self.headers.get('Content-Length','0')) > 1024: raise ValueError('Pedido muito grande')
            dados=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))))
            if self.path.startswith('/api/assistir/'):
                if self.path=='/api/assistir/iniciar':
                    item_id=dados.get('id')
                    item=next((x for x in itens() if x['id']==item_id),None) or animefire_direto.localizar_id(item_id)
                    result=assistir_temporario.iniciar(item)
                elif self.path=='/api/assistir/status':result=assistir_temporario.status(dados.get('sessao'))
                else:
                    assistir_temporario.liberar(dados.get('sessao'),dados.get('id'),dados.get('posicao'),dados.get('duracao'))
                    result={'ok':True}
                return self.reply(200,json.dumps(result,ensure_ascii=False),'application/json; charset=utf-8')
            if self.path in ('/api/revisar-titulo','/api/status-titulo'):
                pagina = dados.get('pagina','')
                item = next((x for x in itens() if x['pagina']==pagina),None)
                if not item: raise ValueError('Título não encontrado no catálogo')
                if item.get('direto'):
                    if self.path == '/api/revisar-titulo':
                        aid=animefire_direto.catalogo.slug_id(pagina)
                        if not aid:raise ValueError('Título AnimeFire inválido')
                        animefire_direto.catalogo.atualizar(aid)
                    return self.reply(200,json.dumps({'estado':'concluida','mensagem':'Lista de episódios atualizada.'}),'application/json; charset=utf-8')
                fonte = {'BaixeTorrent':'baixe','AnimesTorrents':'anime'}.get(item['fonte'],'planeta')
                with sqlite3.connect(DB,timeout=30) as db:
                    if self.path == '/api/revisar-titulo': revisar_versoes.solicitar(db,fonte,pagina)
                    resultado = revisar_versoes.status(db,pagina)
                return self.reply(200,json.dumps(resultado),'application/json; charset=utf-8')
            if self.path == '/api/atualizar-repositorio':
                with ESTADO_ATUALIZACAO_LOCK:
                    for nome in ('planeta','baixe','anime','animefire'):
                        if ESTADO_ATUALIZACAO[nome]['estado'] not in ('aguardando_importacao','verificando'):
                            ESTADO_ATUALIZACAO[nome] = {'estado':'solicitado','mensagem':'Verificação solicitada'}
                VERIFICAR_NOVIDADES.set(); VERIFICAR_BAIXE.set(); VERIFICAR_ANIME.set(); VERIFICAR_ANIMEFIRE.set()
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
                # Refresh direct registrations even when a library request cleared the player registry.
                direct=animefire_direto.listar()
                animefire_direto.biblioteca(direct,videos(),player)
                # Somente vídeos concluídos são registrados para reprodução.
                with STREAMS_LOCK: stream=STREAMS.get(dados.get('id'))
                if stream:
                    with player.LOCK:player.VIDEOS[dados.get('id')]={'hash':stream['hash'],'path':stream['path'],'base':stream['base'],'original':stream['original']}
                player.progresso(dados.get('id'),dados.get('posicao'),dados.get('duracao'))
                return self.reply(200,json.dumps({'ok':True}),'application/json')
            if self.path in ('/api/arquivos','/api/extrair','/api/extracao'):
                hash_ = dados.get('hash','')
                if self.path == '/api/extracao':
                    if not isinstance(hash_,str) or not re.fullmatch('[0-9a-f]{40}',hash_): raise ValueError('Torrent inválido')
                    chave = hash_ + ':' + str(dados.get('indice'))
                    with EXTRACOES_LOCK: estado = EXTRACOES.get(chave, {'estado':'inexistente','mensagem':''}).copy()
                    return self.reply(200,json.dumps(estado),'application/json')
                torrent, arquivos = arquivos_torrent(hash_)
                if self.path == '/api/arquivos':
                    resultado=[{'indice':f.get('index',n),'nome':f['name'],'tamanho':f['size'],'compactado':extrair_arquivos.suportado(Path(f['name'])) and f.get('progress',0)>=1} for n,f in enumerate(arquivos)]
                    return self.reply(200,json.dumps({'arquivos':resultado}),'application/json')
                indice=dados.get('indice'); caminho=arquivo_torrent(torrent,arquivos,indice); chave=hash_+':'+str(indice)
                with EXTRACOES_LOCK:
                    if EXTRACOES.get(chave,{}).get('estado')=='em_andamento': raise ValueError('Extração já está em andamento')
                    EXTRACOES[chave]={'estado':'em_andamento','mensagem':'Extraindo...'}
                threading.Thread(target=extrair_tarefa,args=(chave,caminho),daemon=True).start()
                return self.reply(200,json.dumps({'estado':'em_andamento'}),'application/json')
            if self.path == '/api/controle':
                hash_ = dados.get('hash', '')
                acao = dados.get('acao', '')
                if not isinstance(hash_, str) or not re.fullmatch('[0-9a-f]{40}', hash_): raise ValueError('Torrent inválido')
                if acao not in ('pausar','continuar','excluir'): raise ValueError('Ação inválida')
                item=next((x for x in itens() if x['hash']==hash_),None)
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
            if not item or item.get('animefire_titulo'):raise ValueError('Escolha um episódio para baixar.')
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

def main():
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
    print('\nAbra no Safari do iPhone, conectado ao mesmo Wi-Fi:')
    print(f'http://{ip}:8765/')
    print('Downloads em:',videos()); print('Mantenha esta janela e o qBittorrent abertos. Ctrl+C encerra o catálogo.')
    tmdb_file = PASTA/'tmdb_credenciais.dat'
    if tmdb_file.exists(): tmdb_dados.iniciar(dpapi(tmdb_file.read_bytes(),False).decode('utf8'))
    threading.Thread(target=assistir_temporario.rotina,daemon=True).start()
    threading.Thread(target=rotina_atualizacao, args=('planeta', VERIFICAR_NOVIDADES, ENCERRAR_NOVIDADES, atualizar_novidades.verificar, atualizar_novidades.pronto), daemon=True).start()
    threading.Thread(target=rotina_atualizacao, args=('baixe', VERIFICAR_BAIXE, ENCERRAR_NOVIDADES, coletar_baixetorrent.novidades, coletar_baixetorrent.pronto), daemon=True).start()
    threading.Thread(target=rotina_atualizacao, args=('anime', VERIFICAR_ANIME, ENCERRAR_NOVIDADES, coletar_animestorrents.novidades, coletar_animestorrents.pronto), daemon=True).start()
    threading.Thread(target=rotina_animefire,daemon=True).start()
    threading.Thread(target=revisar_versoes.rotina_individual, args=(ENCERRAR_NOVIDADES, atualizar_novidades.pronto, coletar_baixetorrent.pronto, coletar_animestorrents.pronto), daemon=True).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: ENCERRAR_NOVIDADES.set(); VERIFICAR_NOVIDADES.set(); VERIFICAR_BAIXE.set(); VERIFICAR_ANIME.set(); VERIFICAR_ANIMEFIRE.set()

if __name__=='__main__': main()
