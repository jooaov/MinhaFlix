"""Revisão incremental e retomável de páginas já indexadas."""
import importacoes
import json, sqlite3, threading, time
from urllib.parse import urljoin, urlencode, urlparse
from urllib.robotparser import RobotFileParser
from pathlib import Path
import coletar_torrents as planeta
import coletar_baixetorrent as baixe
import coletar_animestorrents as anime
import coletar_torrentfilmeshd as torrenthd
import deduplicar

DB = Path(__file__).resolve().parent / 'progresso_torrents.sqlite3'
LOCKS = {'planeta': threading.Lock(), 'baixe': threading.Lock(), 'anime': threading.Lock(), 'torrenthd': threading.Lock()}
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
    db.execute("INSERT INTO revisao_individual(url,fonte,estado) VALUES (?,?,'pendente') ON CONFLICT(url) DO UPDATE SET estado='pendente', novas=0, tentativas=0, proxima=0, erro='' WHERE estado NOT IN ('pendente','verificando')",(url,fonte))
    db.commit()

def status(db,url):
    schema(db)
    row=db.execute('SELECT fonte,estado,novas,tentativas,erro FROM revisao_individual WHERE url=?',(url,)).fetchone()
    if not row:return {'estado':'inexistente','mensagem':'Nenhuma atualização solicitada'}
    fonte,estado,novas,tentativas,erro=row
    if estado=='verificando': msg='Verificando esta página.'
    elif estado=='concluida': msg='Atualização concluída: '+str(novas)+' nova(s) versão(ões).'
    elif tentativas: msg='Falha temporária; nova tentativa: '+erro
    else: msg='Na fila; aguarda a conclusão da importação inicial.'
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
    if fonte in ('baixe','anime','torrenthd'):
        modulo={'baixe':baixe,'anime':anime,'torrenthd':torrenthd}[fonte]
        p=modulo.Post();p.feed(modulo.obter(url,robots).decode('utf8','replace'))
        if not p.title: raise ValueError('Página sem título reconhecido')
        return [(link,(idioma.lower().replace(' ','_') if idioma else 'sem_idioma'),str(i),qualidade,label,tamanho) for i,(link,idioma,qualidade,tamanho,label) in enumerate(p.variants)]
    def obter(url,data=None):
        if not robots.can_fetch(planeta.AGENT,url): raise RuntimeError('Bloqueado pelo robots.txt: '+url)
        return planeta.fetch(url,data)
    p=planeta.Links();p.feed(obter(url).decode('utf8','replace'))
    if not p.titulo: raise ValueError('Página sem título reconhecido')
    result=[]
    for post,group,index,qualidade,formato,tamanho in set(p.buttons):
        payload=urlencode({'action':'lumen_dl_reveal','post_id':post,'group':group,'kind':'download','index':index}).encode()
        obj=json.loads(obter(urljoin(planeta.BASE,'wp-admin/admin-ajax.php'),payload))
        link=obj.get('data',{}).get('url','') if obj.get('success') else ''
        if not planeta.torrent(link): raise ValueError('O site não retornou um link válido')
        result.append((link,group,index,qualidade,formato,tamanho))
    direct={v[0] for v in result}
    for link in p.links-direct: result.append((link,'sem_idioma',deduplicar.identificador(link) or __import__('hashlib').sha256(link.encode()).hexdigest(),'','',''))
    return result

def rotina_individual(stop, pronto_planeta, pronto_baixe, pronto_anime, pronto_torrenthd):
    with sqlite3.connect(DB,timeout=30) as db:
        schema(db); db.execute("UPDATE revisao_individual SET estado='pendente' WHERE estado='verificando'"); db.commit()
    while not stop.is_set():
        try:
            with sqlite3.connect(DB,timeout=30) as db:
                schema(db)
                row=None
                for candidato in db.execute("SELECT url,fonte,tentativas FROM revisao_individual WHERE estado='pendente' AND proxima<=? ORDER BY rowid",(time.time(),)).fetchall():
                    if importacoes.pausada(candidato[1]):continue
                    if {'baixe':pronto_baixe,'anime':pronto_anime,'planeta':pronto_planeta,'torrenthd':pronto_torrenthd}[candidato[1]](db):
                        row=candidato; break
                if not row:
                    stop.wait(10); continue
                url,fonte,tentativas=row
                db.execute("UPDATE revisao_individual SET estado='verificando' WHERE url=?",(url,));db.commit()
                try:
                    if fonte=='baixe': robots=baixe.robot()
                    elif fonte=='anime': robots=anime.robot()
                    elif fonte=='torrenthd': robots=torrenthd.robot()
                    else:
                        robots=RobotFileParser();robots.parse(planeta.fetch(urljoin(planeta.BASE,'robots.txt')).decode('utf8','replace').splitlines())
                    candidatos=extrair(fonte,url,robots)
                    if stop.is_set(): return
                    n=guardar(db,fonte,url,candidatos)
                    db.execute("UPDATE revisao_individual SET estado='concluida',novas=?,erro='' WHERE url=?",(n,url));db.commit()
                    if n and db.execute('SELECT count(*) FROM paginas WHERE concluida=0').fetchone()[0]==0: planeta.export(db)
                except Exception as exc:
                    db.rollback();tentativas+=1
                    db.execute("UPDATE revisao_individual SET estado='pendente',tentativas=?,proxima=?,erro=? WHERE url=?",(tentativas,time.time()+min(3600,60*2**min(tentativas-1,6)),str(exc)[:200],url));db.commit()
        except Exception:
            stop.wait(10)
