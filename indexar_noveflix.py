"""Indexa nomes e capítulos públicos do NoveFlix; não libera nem baixa vídeos."""
import importacoes
import argparse,html,json,re,sqlite3,time,urllib.parse,urllib.request,xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DB=ROOT/'noveflix_catalogo.sqlite3'
BASE='https://noveflix.lol/'
AGENT='Mozilla/5.0 (Draquinhaflix catalogue)'
LAST=0.
def obter(url,data=None,referer=None):
 global LAST
 delay=2-(time.monotonic()-LAST)
 if delay>0:time.sleep(delay)
 LAST=time.monotonic();headers={'User-Agent':AGENT}
 if referer:headers['Referer']=referer
 if data is not None:headers['X-Requested-With']='XMLHttpRequest'
 with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=headers),timeout=30) as r:return r.read(4000001)
def db():
 c=sqlite3.connect(DB,timeout=30);c.executescript('CREATE TABLE IF NOT EXISTS titulos(url TEXT PRIMARY KEY,nome TEXT NOT NULL,imagem TEXT NOT NULL,lista TEXT NOT NULL); CREATE TABLE IF NOT EXISTS capitulos(url TEXT PRIMARY KEY,titulo_url TEXT NOT NULL,numero INTEGER NOT NULL); CREATE TABLE IF NOT EXISTS fila(url TEXT PRIMARY KEY,estado TEXT NOT NULL DEFAULT "pendente",erro TEXT NOT NULL DEFAULT "");');return c
class Pagina(HTMLParser):
 def __init__(self):super().__init__();self.nome='';self.imagem='';self.opt=None
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='meta' and a.get('property')=='og:title':self.nome=a.get('content','')
  if tag=='meta' and a.get('property')=='og:image':self.imagem=a.get('content','')
  if tag=='li' and 'dooplay_player_option' in a.get('class','').split() and not self.opt:self.opt={k:a.get('data-'+k,'') for k in ('post','nume','type')}
class Capitulo(HTMLParser):
 def __init__(self):super().__init__();self.items=[];self.atual=None
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='li' and 'chapter-row' in a.get('class','').split() and a.get('data-chapter','').isdigit():self.atual={'numero':int(a['data-chapter'])}
  elif tag=='a' and self.atual is not None and 'url' not in self.atual:self.atual['url']=urllib.parse.urljoin('https://nflixpainel.cc/',a.get('href',''))
 def handle_endtag(self,tag):
  if tag=='li' and self.atual is not None:
   if self.atual.get('url') and urllib.parse.urlsplit(self.atual['url']).hostname=='nflixpainel.cc':self.items.append(self.atual)
   self.atual=None
def indexar(url):
 p=Pagina();p.feed(obter(url).decode('utf8','replace'))
 if not p.opt or not all(p.opt.values()):raise ValueError('Player da página não identificado')
 payload=urllib.parse.urlencode(dict(action='doo_player_ajax',**p.opt)).encode();info=json.loads(obter(urllib.parse.urljoin(BASE,'wp-admin/admin-ajax.php'),payload,url));lista=info.get('embed_url','');u=urllib.parse.urlsplit(lista)
 if u.scheme!='https' or u.hostname!='nflixpainel.cc' or u.path!='/lista.php':raise ValueError('Lista de capítulos não reconhecida')
 parser=Capitulo();parser.feed(obter(lista,referer=url).decode('utf8','replace'))
 if not parser.items:raise ValueError('Nenhum capítulo encontrado')
 with db() as c:
  c.execute('INSERT OR REPLACE INTO titulos VALUES(?,?,?,?)',(url,html.unescape(p.nome),p.imagem,lista));c.executemany('INSERT OR REPLACE INTO capitulos VALUES(?,?,?)',[(x['url'],url,x['numero']) for x in parser.items]);c.execute("INSERT OR REPLACE INTO fila VALUES (?,'ok','')",(url,))
 return len(parser.items)
def main():
 importacoes.aguardar("noveflix")
 ap=argparse.ArgumentParser();ap.add_argument('--todos',action='store_true');args=ap.parse_args()
 with db() as c:
  if args.todos:
   data=obter(urllib.parse.urljoin(BASE,'movies-sitemap1.xml'));root=ET.fromstring(data);urls=[x.text for x in root.iter() if x.tag.endswith('loc') and x.text and urllib.parse.urlsplit(x.text).hostname=='noveflix.lol'];c.executemany('INSERT OR IGNORE INTO fila(url) VALUES(?)',[(u,) for u in urls])
  else:c.execute('INSERT OR IGNORE INTO fila(url) VALUES(?)',('https://noveflix.lol/assistir/avenida-brasil/',))
  rows=c.execute("SELECT url FROM fila WHERE estado='pendente' ORDER BY url").fetchall()
 for n,(url,) in enumerate(rows,1):
  importacoes.aguardar("noveflix")
  try:count=indexar(url);print(f'[{n}/{len(rows)}] {url} | capítulos: {count}',flush=True)
  except Exception as e:
   with db() as c:c.execute("UPDATE fila SET estado='erro',erro=? WHERE url=?",(str(e)[:300],url))
   print(f'[{n}/{len(rows)}] {url} | erro: {type(e).__name__}: {str(e)[:150]}',flush=True)
if __name__=='__main__':
 with importacoes.exclusivo('noveflix') as livre:
  if livre:main()
