"""Importa torrents de filmes e episódios do Torrent Filmes HD."""
import importacoes
import argparse,html,json,re,sqlite3,time,socket,urllib.error,msvcrt
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin,urlparse,urlsplit,urlunsplit,quote
from urllib.request import Request,urlopen
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET
import coletar_torrents as shared
import deduplicar
BASE='https://www.torrentfilmeshd1.org/'
ROOT=Path(__file__).resolve().parent
DB=ROOT/'progresso_torrents.sqlite3'
LOG=ROOT/'atualizacoes_torrentfilmeshd.log'
last=0.0;intervalo=2.0

def fetch(url):
 global last
 for tentativa in range(3):
  delay=intervalo-(time.monotonic()-last)
  if delay>0:time.sleep(delay)
  last=time.monotonic()
  p=urlsplit(url);safe=urlunsplit((p.scheme,p.netloc,quote(p.path,safe="/%:@!$&'()*+,;=-._~"),quote(p.query,safe="%=&;:+,/?@!$'()*-._~"),''))
  try:
   with urlopen(Request(safe,headers={'User-Agent':shared.AGENT}),timeout=45) as r:return r.read()
  except (urllib.error.URLError,TimeoutError,socket.timeout) as exc:
   if isinstance(exc,urllib.error.HTTPError) and exc.code not in (429,500,502,503,504):raise
   if tentativa==2:raise
   delay=10*(tentativa+1)
   if isinstance(exc,urllib.error.HTTPError) and exc.headers.get('Retry-After','').isdigit():delay=max(delay,min(300,int(exc.headers['Retry-After'])))
   time.sleep(delay)

def robot():
 global intervalo
 r=RobotFileParser();r.parse(fetch(urljoin(BASE,'robots.txt')).decode('utf8','replace').splitlines())
 intervalo=max(2.0,r.crawl_delay(shared.AGENT) or r.crawl_delay('*') or 0)
 return r

def obter(url,r):
 if not r.can_fetch(shared.AGENT,url):raise RuntimeError('Bloqueado pelo robots.txt: '+url)
 return fetch(url)

def schema(db):
 db.executescript('CREATE TABLE IF NOT EXISTS torrenthd_mapas(url TEXT PRIMARY KEY,concluido INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS torrenthd_fila(url TEXT PRIMARY KEY,concluida INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS torrenthd_tentativas(url TEXT PRIMARY KEY,tentativas INTEGER NOT NULL,proxima REAL NOT NULL,erro TEXT NOT NULL);')

class Post(HTMLParser):
 def __init__(self):
  super().__init__();self.title='';self.image='';self.h1=False;self.ignore=0;self.suffix=0;self.infigure=0;self.link='';self.capture=False;self.label='';self.variants=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);classes=a.get('class','').split()
  if tag=='noscript':self.ignore+=1
  if self.ignore:return
  if tag=='h1' and not self.title:self.h1=True
  if self.h1 and tag=='span' and 'title-suffix' in classes:self.suffix+=1
  if tag=='figure' and 'movie-featured-image' in classes:self.infigure+=1
  if tag=='img' and self.infigure and not self.image and a.get('src'):self.image=urljoin(BASE,a['src'])
  if tag=='a' and shared.torrent(a.get('href','').strip()):self.link=html.unescape(a['href'].strip());self.label=''
  if self.link and tag=='span' and 'download-btn-title' in classes:self.capture=True
 def handle_data(self,data):
  if self.ignore:return
  if self.h1 and not self.suffix:self.title+=data
  if self.link and self.capture:self.label+=data
 def handle_endtag(self,tag):
  if tag=='noscript' and self.ignore:self.ignore-=1;return
  if self.ignore:return
  if tag=='h1' and self.h1:self.h1=False;self.title=' '.join(self.title.split())
  if tag=='span' and self.suffix:self.suffix-=1
  if tag=='figure' and self.infigure:self.infigure-=1
  if tag=='span' and self.capture:self.capture=False
  if tag=='a' and self.link:
   from urllib.parse import parse_qs,urlsplit
   dn=parse_qs(urlsplit(self.link).query).get('dn',[''])[0];label=' '.join(self.label.split()) or dn
   text=label+' '+dn;quality=re.search(r'\b(?:2160|1080|720|480)p\b|\b4k\b',text,re.I);size=re.search(r'\b\d+[.,]?\d*\s*(?:gb|mb|tb)\b',text,re.I)
   idioma='Multi-Áudio' if re.search(r'multi.audio',text,re.I) else ('Dual áudio' if re.search(r'dual',text,re.I) else ('Legendado' if re.search(r'multi.subs|legendad',text,re.I) else ('Dublado' if re.search(r'dublado',text,re.I) else ('Nacional' if re.search(r'nacional',text,re.I) else ''))))
   self.variants.append((self.link,idioma,quality.group(0) if quality else '',size.group(0) if size else '',label));self.link='';self.label='';self.capture=False


def salvar(db,url,p):
 if not p.title:raise ValueError('Título não encontrado: '+url)
 db.execute('BEGIN IMMEDIATE')
 raw=len(p.variants);valid=set(deduplicar.filtrar(db,url,[x[0] for x in p.variants],'torrenthd'));seen=set();p.variants=[x for x in p.variants if x[0] in valid and not (x[0] in seen or seen.add(x[0]))]
 db.execute('INSERT OR IGNORE INTO paginas(url,concluida) VALUES (?,1)',(url,));db.execute('INSERT OR REPLACE INTO detalhes VALUES (?,?,?)',(url,p.title,p.image))
 db.execute('DELETE FROM opcoes WHERE pagina=?',(url,));db.execute('DELETE FROM links WHERE pagina=?',(url,))
 for i,(link,idioma,qualidade,tamanho,label) in enumerate(p.variants):
  group=idioma.lower().replace(' ','_') if idioma else 'sem_idioma'
  db.execute('INSERT OR IGNORE INTO links VALUES (?,?)',(url,link));db.execute('INSERT INTO opcoes VALUES (?,?,?,?,?,?,?)',(url,group,str(i),link,qualidade,label,tamanho))
 db.execute('UPDATE torrenthd_fila SET concluida=1 WHERE url=?',(url,));db.commit()
 return raw,len(p.variants)

def indexar(db,url,r):
 p=Post();p.feed(obter(url,r).decode('utf8','replace'));return salvar(db,url,p)

def pronto(db):
 try:return db.execute('SELECT count(*) FROM torrenthd_fila').fetchone()[0]>0 and db.execute('SELECT count(*) FROM torrenthd_fila WHERE concluida=0').fetchone()[0]==0 and db.execute('SELECT count(*) FROM torrenthd_mapas').fetchone()[0]>0 and db.execute('SELECT count(*) FROM torrenthd_mapas WHERE concluido=0').fetchone()[0]==0
 except sqlite3.Error:return False

class Recentes(HTMLParser):
 def __init__(self):super().__init__();self.urls=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);classes=a.get('class','').split()
  if tag=='a' and ('film-card-link' in classes or 'button-primary' in classes):
   u=urljoin(BASE,a.get('href',''))
   parsed=urlparse(u)
   if parsed.scheme in ('http','https') and parsed.hostname in ('www.torrentfilmeshd1.org','www.torrentfilmeshd3.net'):
    self.urls.append(urljoin(BASE,parsed.path))


def novidades():
 if importacoes.pausada("torrenthd"):return False
 with sqlite3.connect(DB,timeout=20) as db:
  if not pronto(db):return False
  r=robot();p=Recentes();p.feed(obter(BASE,r).decode('utf8','replace'))
  if not p.urls:raise RuntimeError('Lista de lançamentos não encontrada')
  n=0
  for url in dict.fromkeys(p.urls):
   if importacoes.pausada("torrenthd"):break
   if db.execute('SELECT 1 FROM paginas WHERE url=?',(url,)).fetchone():continue
   indexar(db,url,r);n+=1
   titulo=db.execute('SELECT titulo FROM detalhes WHERE pagina=?',(url,)).fetchone()
   with LOG.open('a',encoding='utf8') as f:
    f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+f'{titulo[0] if titulo else url} | {url}\n')
  if n and db.execute('SELECT count(*) FROM paginas WHERE concluida=0').fetchone()[0]==0:shared.export(db)
  with LOG.open('a',encoding='utf8') as f:f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+f'{n} título(s) novo(s).\n')
  return True

def main():
 importacoes.aguardar("torrenthd")
 ap=argparse.ArgumentParser();ap.add_argument('--limite',type=int,default=0);args=ap.parse_args()
 with sqlite3.connect(DB,timeout=30) as db:
  schema(db);deduplicar.preparar(db);db.commit();r=robot();mapa=urljoin(BASE,'sitemap_index.xml')
  db.execute('INSERT OR IGNORE INTO torrenthd_mapas(url) VALUES (?)',(mapa,));db.commit()
  while row:=db.execute('SELECT url FROM torrenthd_mapas WHERE concluido=0 LIMIT 1').fetchone():
   importacoes.aguardar("torrenthd")
   url=row[0];print('Mapa:',url,flush=True);root=ET.fromstring(obter(url,r));kind=root.tag.rsplit('}',1)[-1]
   for node in root:
    loc=next((x.text for x in node if x.tag.rsplit('}',1)[-1]=='loc'),None)
    if not loc or urlparse(loc).netloc!=urlparse(BASE).netloc:continue
    if kind=='sitemapindex' and re.search(r'/post-sitemap\d*\.xml$',loc):db.execute('INSERT OR IGNORE INTO torrenthd_mapas(url) VALUES (?)',(loc,))
    elif kind=='urlset':db.execute('INSERT OR IGNORE INTO torrenthd_fila(url) VALUES (?)',(loc,))
   db.execute('UPDATE torrenthd_mapas SET concluido=1 WHERE url=?',(url,));db.commit()
  done=0
  while not args.limite or done<args.limite:
   importacoes.aguardar("torrenthd")
   row=db.execute("SELECT f.url FROM torrenthd_fila f LEFT JOIN torrenthd_tentativas t ON t.url=f.url WHERE f.concluida=0 AND (t.proxima IS NULL OR t.proxima<=?) ORDER BY f.rowid LIMIT 1",(time.time(),)).fetchone()
   if not row:
    remain=db.execute('SELECT count(*) FROM torrenthd_fila WHERE concluida=0').fetchone()[0]
    if not remain:break
    print(f'{remain} página(s) pendente(s); aguardando nova tentativa.',flush=True);time.sleep(30);continue
   url=row[0]
   if db.execute('SELECT 1 FROM links WHERE pagina=? LIMIT 1',(url,)).fetchone():
    db.execute('UPDATE torrenthd_fila SET concluida=1 WHERE url=?',(url,));db.execute('DELETE FROM torrenthd_tentativas WHERE url=?',(url,));db.commit();continue
   print('Página:',url,flush=True)
   try:
    found,added=indexar(db,url,r);db.execute('DELETE FROM torrenthd_tentativas WHERE url=?',(url,));db.commit();done+=1
    if done%25==0:shared.export(db)
    print(f'Torrents encontrados: {found}; indexados: {added}; duplicados ignorados: {found-added}.',flush=True)
   except Exception as exc:
    db.rollback();previous=db.execute('SELECT tentativas FROM torrenthd_tentativas WHERE url=?',(url,)).fetchone();n=(previous[0] if previous else 0)+1;delay=min(3600,60*2**min(n-1,6))
    db.execute('INSERT OR REPLACE INTO torrenthd_tentativas VALUES (?,?,?,?)',(url,n,time.time()+delay,str(exc)[:500]));db.commit();print('Erro, tentará novamente:',str(exc),flush=True)
  if db.execute('SELECT count(*) FROM paginas WHERE concluida=0').fetchone()[0]==0:shared.export(db)
  print('Páginas pendentes:',db.execute('SELECT count(*) FROM torrenthd_fila WHERE concluida=0').fetchone()[0],flush=True)

if __name__=='__main__':
 with (ROOT/'torrenthd_importacao.lock').open('a+b') as lock:
  lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
  try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:print('Importação já está em andamento.')
  else:
   try:
    while True:
     try:main();break
     except KeyboardInterrupt:raise
     except Exception as exc:print('Falha temporária; retomando em 60 segundos:',exc,flush=True);time.sleep(60)
   except KeyboardInterrupt:print('Interrompido; execute novamente para continuar.',flush=True)
   finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
