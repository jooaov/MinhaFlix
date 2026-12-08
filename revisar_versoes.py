"""Revisão incremental e retomável de páginas já indexadas."""
import importacoes
import json, sqlite3, threading, time
from urllib.error import HTTPError
from contextlib import closing
import animefire_catalogo
import coletar_filmeflix
import coletar_redecanais
import coletar_embedyplayer
import embedy_direto
import validar_redecanais
from urllib.parse import urljoin, urlencode, urlparse
from urllib.robotparser import RobotFileParser
from pathlib import Path
import coletar_torrents as planeta
import coletar_baixetorrent as baixe
import coletar_animestorrents as anime
import coletar_torrentfilmeshd as torrenthd
import coletar_apachetorrents as apache
import deduplicar

DB = Path(__file__).resolve().parent / 'progresso_torrents.sqlite3'
LOCKS = {'planeta': threading.Lock(), 'baixe': threading.Lock(), 'anime': threading.Lock(), 'torrenthd': threading.Lock(), 'apache': threading.Lock()}
# Compartilha o limite de requisições com a busca automática por novidades.
for module, name in ((planeta, 'planeta'), (baixe, 'baixe'), (anime, 'anime'), (torrenthd, 'torrenthd')):
    original = module.fetch
    def wrapper(*args, _original=original, _lock=LOCKS[name], **kwargs):
        with _lock:
            return _original(*args, **kwargs)
    module.fetch = wrapper

def schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS revisao_individual (url TEXT PRIMARY KEY, fonte TEXT NOT NULL, estado TEXT NOT NULL, novas INTEGER NOT NULL DEFAULT 0, tentativas INTEGER NOT NULL DEFAULT 0, proxima REAL NOT NULL DEFAULT 0, erro TEXT NOT NULL DEFAULT '')")
    db.commit()

def solicitar(db,fonte,url):
    schema(db)
    db.execute("INSERT INTO revisao_individual(url,fonte,estado) VALUES (?,?,'pendente') ON CONFLICT(url) DO UPDATE SET estado='pendente', novas=0, tentativas=0, proxima=0, erro='' WHERE estado NOT IN ('pendente','verificando') OR (estado='pendente' AND tentativas>=4)",(url,fonte))
    db.commit()

def status(db,url):
    schema(db)
    row=db.execute('SELECT fonte,estado,novas,tentativas,erro FROM revisao_individual WHERE url=?',(url,)).fetchone()
    if not row:return {'estado':'inexistente','mensagem':'Nenhuma atualização solicitada'}
    fonte,estado,novas,tentativas,erro=row
    if fonte == 'redecanais':
        with coletar_redecanais.db() as c:
            pausada=coletar_redecanais.importacao_pausada(c)
    else:pausada=importacoes.pausada(fonte)
    if pausada and estado=='pendente':msg='Origem pausada no menu Servidor.'
    elif estado=='verificando': msg='Verificando episódios e fontes.'
    elif estado=='erro': msg=erro or 'Não foi possível atualizar esta origem.'
    elif estado=='concluida': msg=erro or 'Atualização concluída: '+str(novas)+' nova(s) versão(ões).'
    elif tentativas: msg='Falha temporária; nova tentativa: '+erro
    else: msg='Na fila de atualização deste título.'
    return {'estado':estado,'mensagem':msg,'novas':novas}

def guardar(db, fonte, url, candidatos):
    """Adiciona versões novas sem apagar ou alterar as já existentes."""
    db.execute('BEGIN IMMEDIATE')
    added=0
    for link, grupo, indice, qualidade, formato, tamanho in candidatos:
        if not planeta.torrent(link): continue
        h=deduplicar.identificador(link)
        if h and db.execute('SELECT 1 FROM magnet_indice WHERE hash=? LIMIT 1',(h,)).fetchone(): continue
        if db.execute('SELECT 1 FROM links WHERE link=? LIMIT 1',(link,)).fetchone(): continue
        indice=str(indice); grupo=str(grupo or 'sem_idioma')
        if db.execute('SELECT 1 FROM opcoes WHERE pagina=? AND grupo=? AND indice=?',(url,grupo,indice)).fetchone():
            indice='revisao_'+__import__('hashlib').sha256(link.encode()).hexdigest()
        db.execute('INSERT OR IGNORE INTO links(pagina,link) VALUES (?,?)',(url,link))
        db.execute('INSERT INTO opcoes VALUES (?,?,?,?,?,?,?)',(url,grupo,indice,link,qualidade or '',formato or '',tamanho or ''))
        if h: db.execute('INSERT INTO magnet_indice(hash,pagina,link,fonte) VALUES (?,?,?,?)',(h,url,link,fonte))
        added+=1
    db.commit()
    return added

def extrair(fonte,url,robots):
    if fonte in ('baixe','anime','torrenthd','apache'):
        modulo={'baixe':baixe,'anime':anime,'torrenthd':torrenthd,'apache':apache}[fonte]
        p=modulo.Post();p.feed(modulo.obter(url,robots).decode('utf8','replace'))
        if not p.title: raise ValueError('Página sem título reconhecido')
        return [(link,(idioma.lower().replace(' ','_') if idioma else 'sem_idioma'),str(i),qualidade,label,tamanho) for i,(link,idioma,qualidade,tamanho,label) in enumerate(p.variants)]
    def obter(url,data=None):
        if not robots.can_fetch(planeta.AGENT,url): raise RuntimeError('Bloqueado pelo robots.txt: '+url)
        return planeta.fetch(url,data,referer=pagina) if data else planeta.fetch(url)
    pagina=url
    p=planeta.Links();p.feed(obter(url).decode('utf8','replace'))
    if not p.titulo: raise ValueError('Página sem título reconhecido')
    result=[]; rejeitados=0
    for post,group,index,qualidade,formato,tamanho in set(p.buttons):
        payload=urlencode({'action':'lumen_dl_reveal','post_id':post,'group':group,'kind':'download','index':index}).encode()
        try:obj=json.loads(obter(urljoin(planeta.BASE,'wp-admin/admin-ajax.php'),payload))
        except HTTPError as exc:
            if exc.code!=400:raise
            rejeitados+=1
            continue
        link=obj.get('data',{}).get('url','') if obj.get('success') else ''
        if not planeta.torrent(link):
            rejeitados+=1
            continue
        result.append((link,group,index,qualidade,formato,tamanho))
    direct={v[0] for v in result}
    for link in p.links-direct: result.append((link,'sem_idioma',deduplicar.identificador(link) or __import__('hashlib').sha256(link.encode()).hexdigest(),'','',''))
    if rejeitados and not result:
        raise RuntimeError('O Planeta Filmes recusou as opções de download desta página.')
    return result


def revisar_direto(fonte,url,stop):
    if fonte=='redecanais':
        return revisar_redecanais(url,stop)
    if fonte=='filmeflix':
        tipo='tv' if '/series/' in urlparse(url).path else 'movie'
        return coletar_filmeflix.indexar(url,tipo), 'Catálogo do FilmeFlix atualizado. As fontes são conferidas pelo indexador de players.'
    if fonte=='animefire':
        aid=animefire_catalogo.slug_id(url)
        if not aid:raise ValueError('Título inválido do AnimeFire.')
        with closing(animefire_catalogo.db()) as db:
            antes=db.execute('SELECT count(*) FROM episodios WHERE anime_id=?',(aid,)).fetchone()[0]
        depois=animefire_catalogo.atualizar(aid)['total']
        novos=max(0,depois-antes)
        return novos,f'{novos} episódio(s) novo(s); {depois} no AnimeFire.'
    if fonte=='embedy':
        if embedy_direto.id_episodio(url):
            coletar_embedyplayer.agendar_serie(url)
            return 0,'Série enviada à fila prioritária do EmbedyPlayer para descobrir episódios e verificar o Player 6.'
        return 0,'O EmbedyPlayer resolve a fonte atual na hora de reproduzir.'
    raise ValueError('Origem sem atualização individual.')


def revisar_redecanais(url,stop):
    rc=coletar_redecanais
    tipo=rc.tipo_url(url)
    if tipo not in ('tv','movie'):raise ValueError('Obra inválida do RedeCanais.')

    def interromper():
        with rc.db() as db:
            if stop.is_set() or rc.importacao_pausada(db):
                raise InterruptedError('A importação está pausada.')
            if float(rc.config(db,'rc_suspenso_ate') or 0)>time.time():
                raise InterruptedError('O RedeCanais pediu uma pausa temporária nas consultas.')

    interromper()
    with rc.db() as db:
        url=rc.existente(db,url)
    rc.indexar(url,tipo)
    with rc.db() as db:
        if tipo=='tv':
            paginas=db.execute('''SELECT e.url,q.estado FROM episodios e JOIN fila q ON q.url=e.url
                WHERE e.serie=? ORDER BY e.temporada,e.numero''',(url,)).fetchall()
        else:paginas=[(url,'concluida')]
    indexados=liberados=indisponiveis=0
    falhas=0
    for pagina,estado in paginas:
        interromper()
        try:
            if estado!='concluida':
                rc.indexar(pagina,'episode')
                indexados+=1
            with rc.db() as db:
                ref=db.execute('''SELECT f.post,f.tipo FROM fontes f LEFT JOIN rc_video_verificado v
                    ON v.url=f.url AND v.post=f.post WHERE f.url=? AND f.numero='4'
                    AND coalesce(v.ok,0)=0''',(pagina,)).fetchone()
            if ref:
                validada=validar_redecanais.verificar(pagina,*ref,stop,segunda_tentativa=True)
                liberados+=int(validada)
                indisponiveis+=int(not validada)
        except rc.AcessoSuspenso:
            raise
        except (OSError,ValueError,sqlite3.Error) as exc:
            falhas+=1
            rc.log(f'Revisão manual: {pagina}',str(exc)[:200])
    detalhe=f'{len(paginas)} página(s) na obra; {indexados} episódio(s) indexado(s); {liberados} fonte(s) liberada(s).'
    if indisponiveis:detalhe+=f' {indisponiveis} fonte(s) indisponível(is) na validação.'
    if falhas:detalhe+=f' {falhas} página(s) com falha.'
    return indexados+liberados,detalhe


def rotina_individual(stop, fontes):
    with closing(sqlite3.connect(DB,timeout=30)) as db:
        schema(db)
        db.execute("UPDATE revisao_individual SET estado='pendente' WHERE estado='verificando' AND fonte IN ("+
                   ','.join('?' for _ in fontes)+')',fontes)
        db.commit()
    while not stop.is_set():
        try:
            with closing(sqlite3.connect(DB,timeout=30)) as db:
                pausas=importacoes.pausadas()
                ativas=tuple(f for f in fontes if f not in pausas)
                if 'redecanais' in ativas:
                    with coletar_redecanais.db() as rc:
                        if coletar_redecanais.importacao_pausada(rc):ativas=()
                row=None
                if ativas:
                    row=db.execute("SELECT url,fonte,tentativas FROM revisao_individual WHERE estado='pendente' "
                        "AND proxima<=? AND fonte IN ("+','.join('?' for _ in ativas)+") ORDER BY rowid LIMIT 1",
                        (time.time(),*ativas)).fetchone()
                if row:
                    url,fonte,tentativas=row
                    db.execute("UPDATE revisao_individual SET estado='verificando' WHERE url=?",(url,))
                    db.commit()
            if not row:
                stop.wait(2)
                continue
            try:
                if fonte in LOCKS:
                    modulo={'baixe':baixe,'anime':anime,'torrenthd':torrenthd,'apache':apache}.get(fonte)
                    if modulo:robots=modulo.robot()
                    else:
                        robots=RobotFileParser()
                        robots.parse(planeta.fetch(urljoin(planeta.BASE,'robots.txt')).decode('utf8','replace').splitlines())
                    candidatos=extrair(fonte,url,robots)
                    with closing(sqlite3.connect(DB,timeout=30)) as db:
                        n=guardar(db,fonte,url,candidatos)
                        if n and db.execute('SELECT 1 FROM paginas WHERE concluida=0 LIMIT 1').fetchone() is None:
                            planeta.export(db)
                    mensagem=''
                else:n,mensagem=revisar_direto(fonte,url,stop)
                estado,proxima='concluida',0
            except InterruptedError as exc:
                estado,proxima,n,mensagem='pendente',time.time()+20,0,str(exc)
            except Exception as exc:
                tentativas+=1
                estado='pendente' if tentativas<4 else 'erro'
                proxima=time.time()+min(3600,60*2**min(tentativas-1,6))
                n,mensagem=0,str(exc)[:200]
            with closing(sqlite3.connect(DB,timeout=30)) as db, db:
                db.execute("UPDATE revisao_individual SET estado=?,novas=?,tentativas=?,proxima=?,erro=? WHERE url=?",
                           (estado,n,tentativas,proxima,mensagem,url))
        except sqlite3.Error:
            stop.wait(5)
