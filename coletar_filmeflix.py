"""Catálogo FilmeFlix retomável, com verificação incremental de novidades."""
import importacoes
import html,json,re,sqlite3,time,urllib.request,urllib.parse,xml.etree.ElementTree as ET,msvcrt
from html.parser import HTMLParser
from pathlib import Path
ROOT=Path(__file__).resolve().parent;DB=ROOT/'filmeflix_catalogo.sqlite3';BASE='https://filmeflix.surf/';LOG=ROOT/'atualizacoes_filmeflix.log';ULTIMA=0.;INTERVALO=2.

class Conexao(sqlite3.Connection):
 def __exit__(self,*args):
  try:return super().__exit__(*args)
  finally:self.close()

def db():
 c=sqlite3.connect(DB,timeout=30,factory=Conexao);c.executescript('CREATE TABLE IF NOT EXISTS titulos(pagina TEXT PRIMARY KEY,nome TEXT NOT NULL,imagem TEXT NOT NULL,tipo TEXT NOT NULL); CREATE TABLE IF NOT EXISTS episodios(url TEXT PRIMARY KEY,pagina TEXT NOT NULL,temporada INTEGER NOT NULL,numero INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS fila(url TEXT PRIMARY KEY,tipo TEXT NOT NULL,concluida INTEGER NOT NULL DEFAULT 0,tentativas INTEGER NOT NULL DEFAULT 0,proxima REAL NOT NULL DEFAULT 0,erro TEXT NOT NULL DEFAULT ""); CREATE TABLE IF NOT EXISTS config(chave TEXT PRIMARY KEY,valor TEXT NOT NULL); CREATE TABLE IF NOT EXISTS players(url TEXT NOT NULL,numero TEXT NOT NULL,provedor TEXT NOT NULL,nome TEXT NOT NULL,PRIMARY KEY(url,numero)); CREATE TABLE IF NOT EXISTS players_verificados(url TEXT PRIMARY KEY,estado TEXT NOT NULL,atualizado REAL NOT NULL,erro TEXT NOT NULL DEFAULT "");');return c

def fetch(url):
 global ULTIMA
 delay=INTERVALO-(time.monotonic()-ULTIMA)
 if delay>0:time.sleep(delay)
 ULTIMA=time.monotonic();req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (Draquinhaflix catalogue)'})
 with urllib.request.urlopen(req,timeout=30) as r:
  b=r.read(4_000_001)
  if len(b)>4_000_000:raise ValueError('Página muito grande')
  return b

class Pagina(HTMLParser):
 def __init__(self):super().__init__();self.title='';self.inh=False;self.image='';self.links=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='h1' and not self.title:self.inh=True
  if tag=='meta' and a.get('property')=='og:image':self.image=a.get('content','').strip()
  if tag=='a' and a.get('href'):self.links.append(urllib.parse.urljoin(BASE,a['href']))
 def handle_data(self,text):
  if self.inh:self.title+=text
 def handle_endtag(self,tag):
  if tag=='h1':self.inh=False;self.title=' '.join(self.title.split())

def indexar(url,tipo):
 p=Pagina();p.feed(fetch(url).decode('utf8','replace'))
 if not p.title:raise ValueError('Título não encontrado')
 episodes=[]
 if tipo=='tv':
  for link in dict.fromkeys(p.links):
   u=urllib.parse.urlsplit(link);m=re.search(r'-(\d+)x(\d+)/?$',u.path)
   if u.hostname=='filmeflix.surf' and u.path.startswith('/episodios/') and m:episodes.append((link,url,int(m.group(1)),int(m.group(2))))
 with db() as c:
  existed=bool(c.execute('SELECT 1 FROM titulos WHERE pagina=?',(url,)).fetchone())
  before=c.total_changes
  c.execute('INSERT OR REPLACE INTO titulos VALUES (?,?,?,?)',(url,p.title,p.image,tipo))
  before=c.total_changes
  if tipo=='tv':c.executemany('INSERT OR IGNORE INTO episodios VALUES (?,?,?,?)',episodes)
  novos=c.total_changes-before
  c.execute('UPDATE fila SET concluida=1,tentativas=0,proxima=0,erro="" WHERE url=?',(url,))
 print('Página: '+url,flush=True)
 print(('Filmes adicionados: '+str(0 if existed else 1)) if tipo=='movie' else ('Episódios adicionados: '+str(novos)),flush=True)
 return novos if tipo=='tv' else (0 if existed else 1)

def carregar_mapa():
 root=ET.fromstring(fetch(BASE+'sitemap_index.xml'))
 maps=[n.text for n in root.iter() if n.tag.endswith('loc') and re.search(r'/(?:movies|tvshows)-sitemap\d*\.xml$',n.text or '')]
 if not maps:raise ValueError('Mapas de filmes e séries não encontrados')
 with db() as c:
  for url in maps:
   print('Mapa:',url,flush=True);doc=ET.fromstring(fetch(url));tipo='movie' if '/movies-' in url else 'tv'
   for n in doc.iter():
    if n.tag.endswith('loc') and n.text:
     u=urllib.parse.urlsplit(n.text)
     if u.hostname=='filmeflix.surf' and re.fullmatch(r'/(?:filmes|series)/[^/]+/?',u.path):c.execute('INSERT OR IGNORE INTO fila(url,tipo) VALUES (?,?)',(n.text,tipo))
  c.execute("INSERT OR REPLACE INTO config VALUES ('mapas','1')")

def pronto():
 with db() as c:return bool(c.execute("SELECT 1 FROM config WHERE chave='mapas'").fetchone()) and not c.execute('SELECT 1 FROM fila WHERE concluida=0 LIMIT 1').fetchone()

def importar():
 importacoes.aguardar("filmeflix")
 with db() as c:has=c.execute("SELECT 1 FROM config WHERE chave='mapas'").fetchone()
 if not has:carregar_mapa()
 while True:
  importacoes.aguardar("filmeflix")
  with db() as c:
   row=c.execute('SELECT url,tipo,tentativas FROM fila WHERE concluida=0 AND proxima<=? ORDER BY rowid LIMIT 1',(time.time(),)).fetchone();rest=c.execute('SELECT count(*) FROM fila WHERE concluida=0').fetchone()[0]
  if not rest:print('Importação concluída.',flush=True);return
  if not row:print(f'{rest} página(s) aguardando nova tentativa.',flush=True);time.sleep(60);continue
  url,tipo,n=row
  try:indexar(url,tipo)
  except Exception as e:
   delay=min(3600,60*2**min(n,6))
   with db() as c:c.execute('UPDATE fila SET tentativas=?,proxima=?,erro=? WHERE url=?',(n+1,time.time()+delay,str(e)[:300],url))
   print('Falha; tentativa em',delay,'s:',url,str(e)[:200],flush=True)

def novidades():
 if importacoes.pausada("filmeflix"):return False
 if not pronto():return False
 content=fetch(BASE).decode('utf8','replace');heads=list(re.finditer(r'<h2[^>]*>\s*(Novos Episódios|Lançamentos)\s*</h2>',content,re.I));secoes={}
 for i,m in enumerate(heads):
  next_heading=re.search(r'<h2\b',content[m.end():],re.I)
  end=m.end()+next_heading.start() if next_heading else len(content)
  secoes[m.group(1).casefold()]=content[m.end():end]
 if 'novos episódios' not in secoes or 'lançamentos' not in secoes:raise ValueError('Seções de novidades não encontradas')
 new=0;eps=0
 for section in ('lançamentos','novos episódios'):
  links=list(dict.fromkeys(html.unescape(x) for x in re.findall(r'href=[\'\"](https://filmeflix\.surf/(?:filmes|series|episodios)/[^\'\"?#]+)',secoes[section])))
  for url in links:
   if importacoes.pausada("filmeflix"):break
   path=urllib.parse.urlsplit(url).path
   with db() as c:known=c.execute('SELECT 1 FROM episodios WHERE url=?',(url,)).fetchone() if path.startswith('/episodios/') else c.execute('SELECT 1 FROM titulos WHERE pagina=?',(url,)).fetchone()
   if known:continue
   if path.startswith('/episodios/'):
    p=Pagina();p.feed(fetch(url).decode('utf8','replace'));series=next((v for v in p.links if re.fullmatch(r'https://filmeflix\.surf/series/[^/]+/?',v)),None)
    if not series:raise ValueError('Série não identificada: '+url)
    indexar(series,'tv');eps+=1
   else:indexar(url,'movie' if path.startswith('/filmes/') else 'tv');new+=1
   with LOG.open('a',encoding='utf8') as f:
    f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+f'Nova página: {url}\n')
 with LOG.open('a',encoding='utf8') as f:f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+f'{new} título(s) novo(s); {eps} episódio(s) novo(s) verificado(s).\n')
 return True

def main():
 with (ROOT/'filmeflix_importacao.lock').open('a+b') as lock:
  lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
  try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:print('Importação FilmeFlix já está em execução.',flush=True);return
  try:
   while True:
    try:importar();return
    except Exception as e:print('Falha temporária; retomando em 60 segundos:',str(e)[:250],flush=True);time.sleep(60)
  finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
if __name__=='__main__':main()
