import argparse, html, json, re, sqlite3, time, socket, urllib.error, msvcrt
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlsplit, urlunsplit, quote
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
import importacoes
import xml.etree.ElementTree as ET
import coletar_torrents as shared
import deduplicar

BASE='https://www.baixetorrent.org/'
PASTA=Path(__file__).resolve().parent
DB=PASTA/'progresso_torrents.sqlite3'
LOG=PASTA/'atualizacoes_baixetorrent.log'
last=0.0
intervalo=1.0

def codificar_url(url):
    partes=urlsplit(url)
    return urlunsplit((partes.scheme,partes.netloc,quote(partes.path,safe="/%:@!$&'()*+,;=-._~"),quote(partes.query,safe="%=&;:+,/?@!$'()*-._~"),''))

def fetch(url):
    global last
    url=codificar_url(url)
    for tentativa in range(3):
        delay=intervalo-(time.monotonic()-last)
        if delay>0: time.sleep(delay)
        last=time.monotonic()
        try:
            with urlopen(Request(url,headers={'User-Agent':'ColetorTorrents/1.0'}),timeout=45) as r: return r.read()
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            if isinstance(exc,urllib.error.HTTPError) and exc.code not in (429,500,502,503,504):raise
            if tentativa==2:raise
            espera=10*(tentativa+1)
            if isinstance(exc,urllib.error.HTTPError):
                retry=exc.headers.get('Retry-After','')
                if retry.isdigit():espera=max(espera,min(int(retry),300))
            print(f'Falha temporária; tentando novamente em {espera} segundos: {exc}',flush=True)
            time.sleep(espera)

def schema(db):
    db.executescript('CREATE TABLE IF NOT EXISTS baixe_mapas(url TEXT PRIMARY KEY, concluido INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS baixe_fila(url TEXT PRIMARY KEY, concluida INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS baixe_tentativas(url TEXT PRIMARY KEY, tentativas INTEGER NOT NULL, proxima REAL NOT NULL, erro TEXT NOT NULL);')

def robot():
    global intervalo
    r=RobotFileParser(); r.parse(fetch(urljoin(BASE,'robots.txt')).decode('utf8','replace').splitlines())
    intervalo=max(1.0,r.crawl_delay(shared.AGENT) or r.crawl_delay('*') or 0)
    return r

def obter(url, r):
    if not r.can_fetch(shared.AGENT,url):raise RuntimeError('Bloqueado por robots.txt: '+url)
    return fetch(url)

class Post(HTMLParser):
    def __init__(self):
        super().__init__();self.title='';self.inh=False;self.image='';self.link='';self.text='';self.variants=[];self.article=False;self.heading=False;self.heading_text='';self.last_heading='';self.externos=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);classes=a.get('class','').split()
        if tag=='article' and 'article-shell' in classes:self.article=True
        if not self.article:return
        if tag=='h1':self.inh=True;self.text=''
        if tag in ('h2','h3','h4'):self.heading=True;self.heading_text=''
        if tag=='img' and 'wp-post-image' in classes and not self.image:self.image=urljoin(BASE,a.get('src',''))
        if tag=='a' and a.get('href'):
            href=html.unescape(a['href']).strip()
            if shared.torrent(href):
                self.link=urljoin(BASE,href) if not href.lower().startswith('magnet:') else href;self.text=''
            elif 'download-btn' in classes and urlparse(urljoin(BASE,href)).scheme in ('http','https'):
                self.externos.append(urljoin(BASE,href))
    def handle_data(self,data):
        if self.heading:self.heading_text+=data
        if self.inh or self.link:self.text+=data
    def handle_endtag(self,tag):
        if tag in ('h2','h3','h4') and self.heading:
            if self.heading_text.strip():self.last_heading=' '.join(self.heading_text.split())
            self.heading=False
        if tag=='h1' and self.inh:
            value=self.text.strip();self.inh=False;self.text=''
            if value and value!='JavaScript necessário' and not self.title:self.title=value
        if tag=='a' and self.link:
            label=re.sub(r'^\W+','',self.text.strip()) or self.last_heading
            parts=[x.strip().strip(':') for x in label.split('|')]
            qualidade=next((re.search(r'\b(?:2160|1080|720|480)p\b|\b4k\b',x,re.I).group(0) for x in parts if re.search(r'\b(?:2160|1080|720|480)p\b|\b4k\b',x,re.I)),'')
            tamanho=next((re.search(r'\b\d+[.,]?\d*\s*(?:gb|mb|tb)\b',x,re.I).group(0) for x in parts if re.search(r'\b\d+[.,]?\d*\s*(?:gb|mb|tb)\b',x,re.I)),'')
            idioma=next((x for x in parts if re.search(r'áudio|audio|dublado|legendado|português|ingles|inglês|nacional',x,re.I)),'')
            self.variants.append((self.link,idioma,qualidade,tamanho,label));self.link='';self.text=''
        if tag=='article' and self.article:self.article=False

class Recentes(HTMLParser):
    def __init__(self):super().__init__();self.on=False;self.depth=0;self.urls=[];self.finished=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);classes=a.get('class','').split()
        if tag=='div' and 'movies-list' in classes and not self.finished and not self.on:self.on=True;self.depth=1;return
        if not self.on:return
        if tag=='div':self.depth+=1
        if tag=='a' and 'movie-card__media' in classes:
            u=urljoin(BASE,a.get('href',''))
            if urlparse(u).netloc==urlparse(BASE).netloc:self.urls.append(u)
    def handle_endtag(self,tag):
        if self.on and tag=='div':
            self.depth-=1
            if self.depth==0:self.on=False;self.finished=True

def salvar(db,url,p):
    if not p.title: raise ValueError('Título não encontrado: '+url)
    db.execute('BEGIN IMMEDIATE')
    p.variants = deduplicar.baixe(db, url, p.variants)
    db.execute('INSERT OR IGNORE INTO paginas(url,concluida) VALUES (?,1)',(url,))
    db.execute('INSERT OR REPLACE INTO detalhes VALUES (?,?,?)',(url,p.title,p.image))
    db.execute('DELETE FROM opcoes WHERE pagina=?',(url,));db.execute('DELETE FROM links WHERE pagina=?',(url,))
    for i,(link,idioma,qualidade,tamanho,label) in enumerate(p.variants):
        group=idioma.lower().replace(' ','_') if idioma else 'sem_idioma'
        db.execute('INSERT OR IGNORE INTO links VALUES (?,?)',(url,link))
        db.execute('INSERT INTO opcoes VALUES (?,?,?,?,?,?,?)',(url,group,str(i),link,qualidade,label,tamanho))
    db.execute('UPDATE baixe_fila SET concluida=1 WHERE url=?',(url,));db.commit()

def indexar(db,url,r):
    p=Post();p.feed(obter(url,r).decode('utf8','replace'))
    encontrados=len(p.variants)
    salvar(db,url,p)
    if encontrados == 0 and p.externos: print('O botão aponta para outra página; não há magnet ou .torrent direto: '+', '.join(p.externos),flush=True)
    elif encontrados == 0: print('Nenhum link torrent visível na página.',flush=True)
    elif len(p.variants) < encontrados: print(f'Links encontrados: {encontrados}; novos/indexados nesta página: {len(p.variants)}; repetidos ignorados: {encontrados-len(p.variants)}.',flush=True)
    return len(p.variants)

def pronto(db):
    try:return db.execute('SELECT count(*) FROM baixe_fila').fetchone()[0]>0 and db.execute('SELECT count(*) FROM baixe_fila WHERE concluida=0').fetchone()[0]==0 and db.execute('SELECT count(*) FROM baixe_mapas').fetchone()[0]>0 and db.execute('SELECT count(*) FROM baixe_mapas WHERE concluido=0').fetchone()[0]==0
    except sqlite3.Error:return False

def exportar_se_seguro(db):
    # A importação do Planeta usa o mesmo arquivo; evita duas gravações simultâneas.
    if db.execute('SELECT count(*) FROM paginas WHERE concluida=0').fetchone()[0] == 0:
        shared.export(db)

def novidades():
    if importacoes.pausada("baixe"):return False
    with sqlite3.connect(DB,timeout=20) as db:
        if not pronto(db):return False
        r=robot();p=Recentes();p.feed(obter(BASE,r).decode('utf8','replace'))
        if not p.finished: raise RuntimeError('Não foi encontrada a lista Últimos filmes e séries')
        novos=0
        for url in dict.fromkeys(p.urls):
            if importacoes.pausada("baixe"):break
            if db.execute('SELECT 1 FROM paginas WHERE url=?',(url,)).fetchone():continue
            indexar(db,url,r);novos+=1
            titulo=db.execute('SELECT titulo FROM detalhes WHERE pagina=?',(url,)).fetchone()
            with LOG.open('a',encoding='utf8') as f:
                f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+f'{titulo[0] if titulo else url} | {url}\n')
        if novos:exportar_se_seguro(db)
        with LOG.open('a',encoding='utf8') as f:f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+f'{novos} título(s) novo(s).\n')
        return True

def rotina(trigger,stop):
    while not stop.is_set():
        try:
            if novidades():trigger.clear();trigger.wait(3600)
            else:stop.wait(60)
        except Exception as exc:
            with LOG.open('a',encoding='utf8') as f:f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+str(exc)+'\n')
            trigger.clear();trigger.wait(3600)

def main():
    importacoes.aguardar("baixe")
    ap=argparse.ArgumentParser();ap.add_argument('--limite',type=int,default=0);args=ap.parse_args()
    with sqlite3.connect(DB,timeout=20) as db:
        schema(db);deduplicar.preparar(db);db.commit();db.execute('INSERT OR IGNORE INTO baixe_mapas(url) VALUES (?)',(urljoin(BASE,'sitemap.xml'),));db.commit();r=robot()
        while row:=db.execute('SELECT url FROM baixe_mapas WHERE concluido=0 LIMIT 1').fetchone():
            importacoes.aguardar("baixe")
            url=row[0];print('Mapa:',url,flush=True);root=ET.fromstring(obter(url,r));kind=root.tag.rsplit('}',1)[-1]
            for node in root:
                loc=next((x.text for x in node if x.tag.rsplit('}',1)[-1]=='loc'),None)
                if not loc or urlparse(loc).netloc!=urlparse(BASE).netloc:continue
                if kind=='sitemapindex' and re.search(r'/post-sitemap\d*\.xml$',loc):db.execute('INSERT OR IGNORE INTO baixe_mapas(url) VALUES (?)',(loc,))
                elif kind=='urlset':db.execute('INSERT OR IGNORE INTO baixe_fila(url) VALUES (?)',(loc,))
            db.execute('UPDATE baixe_mapas SET concluido=1 WHERE url=?',(url,));db.commit()
        done=0
        while not args.limite or done<args.limite:
            importacoes.aguardar("baixe")
            row=db.execute("SELECT f.url FROM baixe_fila f LEFT JOIN baixe_tentativas t ON t.url=f.url WHERE f.concluida=0 AND (t.proxima IS NULL OR t.proxima<=?) ORDER BY f.rowid LIMIT 1",(time.time(),)).fetchone()
            if not row:
                restantes=db.execute('SELECT count(*) FROM baixe_fila WHERE concluida=0').fetchone()[0]
                if not restantes:break
                proxima=db.execute('SELECT min(t.proxima) FROM baixe_tentativas t JOIN baixe_fila f ON f.url=t.url WHERE f.concluida=0').fetchone()[0]
                espera=max(1,min(60,(proxima-time.time()) if proxima else 60))
                print(f'{restantes} página(s) pendente(s); aguardando {int(espera)} segundos para nova tentativa.',flush=True)
                time.sleep(espera);continue
            url=row[0]
            if db.execute('SELECT 1 FROM links WHERE pagina=? LIMIT 1',(url,)).fetchone():
                db.execute('UPDATE baixe_fila SET concluida=1 WHERE url=?',(url,))
                db.execute('DELETE FROM baixe_tentativas WHERE url=?',(url,)); db.commit()
                print('Página já tem torrent indexado; ignorada:',url,flush=True)
                continue
            print('Página:',url,flush=True)
            try:
                count=indexar(db,url,r)
                db.execute('DELETE FROM baixe_tentativas WHERE url=?',(url,));db.commit()
                print('Torrents:',count,flush=True);done+=1
                if done%50==0:exportar_se_seguro(db)
            except Exception as exc:
                db.rollback()
                previous=db.execute('SELECT tentativas FROM baixe_tentativas WHERE url=?',(url,)).fetchone()
                tentativas=(previous[0] if previous else 0)+1
                espera=min(3600,60*(2**min(tentativas-1,6)))
                db.execute('INSERT OR REPLACE INTO baixe_tentativas VALUES (?,?,?,?)',(url,tentativas,time.time()+espera,str(exc)[:500]));db.commit()
                print(f'Erro nesta página; nova tentativa em {espera}s. Continuando: {exc}',flush=True)
        exportar_se_seguro(db);print('Páginas pendentes:',db.execute('SELECT count(*) FROM baixe_fila WHERE concluida=0').fetchone()[0],flush=True)

if __name__=='__main__':
    lockfile=(PASTA/'baixe_importacao.lock').open('a+b')
    lockfile.seek(0);lockfile.write(b'1');lockfile.flush();lockfile.seek(0)
    try:
        msvcrt.locking(lockfile.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        print('A importação do BaixeTorrent já está em execução.',flush=True)
    else:
        try:
            while True:
                try:main();break
                except KeyboardInterrupt:raise
                except Exception as exc:
                    print('Falha temporária na importação; retomando em 60 segundos:',exc,flush=True)
                    time.sleep(60)
        except KeyboardInterrupt:print('Interrompido; execute novamente para continuar.',flush=True)
        finally:
            lockfile.seek(0);msvcrt.locking(lockfile.fileno(),msvcrt.LK_UNLCK,1)
    lockfile.close()
