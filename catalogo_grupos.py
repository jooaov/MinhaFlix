"""Agrupamento conservador de obras por identificador, título e capa."""
import re, unicodedata
from urllib.parse import urlparse

def nome_base(nome):
 nome=re.sub(r'(?i)\s*[-–:]?\s*\d+\s*[ªaº°]?\s*temporada\b.*','',nome or '')
 nome=re.sub(r'(?i)\s*[-–:]?\s*season\s*\d+\b.*','',nome)
 return re.sub(r'\s*\((?:19|20)\d\d\).*','',nome).strip()

def normal(nome):
 nome=unicodedata.normalize('NFKD',nome.casefold())
 return ' '.join(re.sub(r'[^a-z0-9]+',' ',''.join(c for c in nome if not unicodedata.combining(c))).split())

def temporada(item):
 if isinstance(item.get('temporada'),int) and item['temporada']>0:return item['temporada']
 text=' '.join(str(item.get(k) or '') for k in ('nome','arquivo','versao','episodio'))
 m=re.search(r'(?i)(\d+)\s*[ªaº°]?\s*temporada|\bseason\s*(\d+)|(?:S|T)(\d{1,2})[ ._-]*E\d+',text)
 return int(next(g for g in m.groups() if g)) if m else 0

def tipo(x):
 t=x.get('tipo')
 if t in ('movie','tv'):return t
 return 'tv' if temporada(x) or x.get('animefire_titulo') else ''

def agrupar(entries):
 pages={}
 for x in entries:pages.setdefault(x.get('pagina') or x.get('id'),[]).append(x)
 pg=list(pages);parent=list(range(len(pg)));meta=[]
 for page in pg:
  x=pages[page][0];year=re.search(r'\((19\d\d|20\d\d)\)',x.get('nome',''));meta.append({'tipo':tipo(x),'ano':int(year.group(1)) if year else None})
 def root(i):
  while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
  return i
 def join(a,b,reason):
  a=root(a);b=root(b)
  if a==b:return
  aa,bb=meta[a],meta[b]
  if aa['tipo'] and bb['tipo'] and aa['tipo']!=bb['tipo']:return
  if reason=='nome' and aa['tipo']!='tv' and bb['tipo']!='tv' and aa['ano'] and bb['ano'] and aa['ano']!=bb['ano']:return
  parent[b]=a;aa['tipo']=aa['tipo'] or bb['tipo'];aa['ano']=aa['ano'] or bb['ano']
 indexes={'imdb':{},'nome':{},'capa':{}}
 for i,page in enumerate(pg):
  x=pages[page][0];n=normal(nome_base(x.get('nome','')));imdb=x.get('imdb_id');image=x.get('imagem','');u=urlparse(image)
  imagepath=re.sub(r'^/t/p/[^/]+/', '/t/p/',u.path) if u.netloc.lower()=='image.tmdb.org' else u.path
  keys=[('imdb',imdb),('nome',n if len(n)>=4 else None),('capa',u.netloc.lower()+imagepath if u.scheme in ('http','https') and u.path and not any(z in u.path.lower() for z in ('placeholder','sem-capa','no-poster','default')) else None)]
  for kind,key in keys:
   if not key:continue
   # Uma capa só é suficiente com nomes iguais ou um título de série comprovado.
   for other in indexes[kind].get(key,[]):
    join(i,other,kind)
   indexes[kind].setdefault(key,[]).append(i)
 groups={};lookup={}
 for i,page in enumerate(pg):groups.setdefault(root(i),[]).extend(pages[page])
 result=list(groups.values())
 for group in result:
  group.sort(key=lambda x:(bool(x.get('direto') and not x.get('animefire_titulo')), -bool(x.get('imagem')),x.get('pagina','')))
  for x in group:lookup[x.get('pagina')]=group
 return result,lookup
