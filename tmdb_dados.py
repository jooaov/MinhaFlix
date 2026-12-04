"""Busca de metadados TMDB com cache local e processamento em segundo plano."""
import difflib,json,re,sqlite3,threading,time,unicodedata,urllib.parse,urllib.request,urllib.error
from pathlib import Path
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DB=ROOT/'tmdb_cache.sqlite3'
LOCK=threading.Lock(); STOP=threading.Event(); WAKE=threading.Event(); CACHE={}; QUEUE={}; KEY=''; NEXT=0.0

def db():
 c=sqlite3.connect(DB,timeout=20)
 c.execute('CREATE TABLE IF NOT EXISTS titulos(pagina TEXT PRIMARY KEY, dados TEXT NOT NULL, atualizado REAL NOT NULL)')
 return c

def iniciar(key):
 global KEY
 KEY=key
 with closing(db()) as c:
  for page,data in c.execute('SELECT pagina,dados FROM titulos'):
   try:CACHE[page]=json.loads(data)
   except ValueError:pass
 threading.Thread(target=trabalhar,daemon=True).start()

def normal(s):
 s=unicodedata.normalize('NFKD',s.casefold());s=''.join(c for c in s if not unicodedata.combining(c))
 return ' '.join(re.sub(r'[^a-z0-9]+',' ',s).split())

def preparar(titulo):
 year=re.search(r'\((19\d\d|20\d\d)\)',titulo)
 temporada=bool(re.search(r'(?i)(?:\d+\s*[ªaº°]?\s*temporada|\bseason\s*\d+)',titulo))
 title=re.sub(r'(?i)\s*[-–:]?\s*\d+\s*[ªaº°]?\s*temporada.*','',titulo)
 title=re.sub(r'\s*\((?:19|20)\d\d\).*','',title).strip()
 return title,int(year.group(1)) if year else None,temporada

def buscar(path,params):
 global NEXT
 espera=NEXT-time.monotonic()
 if espera>0: STOP.wait(espera)
 params=dict(params,api_key=KEY)
 req=urllib.request.Request('https://api.themoviedb.org/3'+path+'?'+urllib.parse.urlencode(params),headers={'Accept':'application/json','User-Agent':'CatalogoPessoal/1.0'})
 NEXT=time.monotonic()+0.30
 with urllib.request.urlopen(req,timeout=20) as r:return json.load(r)

def consultar(titulo):
 nome,ano,serie=preparar(titulo)
 if not nome:return {'estado':'nao_encontrado'}
 resposta=buscar('/search/multi',{'query':nome,'language':'pt-BR','include_adult':'false'})
 candidatos=[]
 for x in resposta.get('results',[]):
  tipo=x.get('media_type');
  if tipo not in ('movie','tv') or (serie and tipo!='tv'):continue
  nomes=[x.get('title',''),x.get('original_title',''),x.get('name',''),x.get('original_name','')]
  alvo=normal(nome);score=max((difflib.SequenceMatcher(None,alvo,normal(n)).ratio() for n in nomes if n),default=0)
  date=x.get('release_date') if tipo=='movie' else x.get('first_air_date')
  ano_tmdb=int(date[:4]) if date and date[:4].isdigit() else None
  if ano and ano_tmdb and not serie and abs(ano-ano_tmdb)>1:continue
  if score>=0.90:candidatos.append((score,x))
 if not candidatos:return {'estado':'nao_encontrado'}
 candidatos.sort(key=lambda z:z[0],reverse=True)
 if len(candidatos)>1 and candidatos[0][0]-candidatos[1][0]<0.02 and candidatos[0][1]['id']!=candidatos[1][1]['id']:
  first,second=candidatos[0][1],candidatos[1][1]
  if not (candidatos[0][0]>=0.99 and first.get('popularity',0)>5*max(1,second.get('popularity',0)) and first.get('vote_count',0)>=30):return {'estado':'nao_encontrado'}
 x=candidatos[0][1];tipo=x['media_type']
 d=buscar('/'+tipo+'/'+str(x['id']),{'language':'pt-BR','append_to_response':'credits'})
 img=lambda path,size:'https://image.tmdb.org/t/p/'+size+path if path else ''
 elenco=[{'nome':a.get('name',''),'personagem':a.get('character',''),'imagem':img(a.get('profile_path'),'w185')} for a in d.get('credits',{}).get('cast',[])[:15]]
 episodios=[]
 season_match=re.search(r'(?i)(\d+)\s*[ªaº°]?\s*temporada',titulo)
 if tipo=='tv' and season_match:
  try:
   season=int(season_match.group(1))
   season_data=buscar('/tv/'+str(x['id'])+'/season/'+str(season),{'language':'pt-BR'})
   episodios=[{'numero':e.get('episode_number'),'temporada':season,'nome':e.get('name',''),'sinopse':e.get('overview',''),'imagem':img(e.get('still_path'),'w300')} for e in season_data.get('episodes',[])]
  except urllib.error.HTTPError as exc:
   if exc.code!=404:raise
 genres=d.get('genres',[])
 return {'estado':'pronto','versao':2,'sinopse':d.get('overview',''),'imagem':img(d.get('poster_path'),'w500'),'elenco':elenco,'titulo':d.get('title') or d.get('name',''),'titulo_original':d.get('original_title') or d.get('original_name',''),'fonte':'TMDB','tipo':tipo,'nota':d.get('vote_average') if d.get('vote_count',0)>0 else None,'generos':[g.get('name','') for g in genres],'genero_ids':[g.get('id') for g in genres],'duracao':d.get('runtime') if tipo=='movie' else None,'data':d.get('release_date') or d.get('first_air_date') or '', 'episodios':episodios}

def agendar(page,title,prioridade=False):
 if not page or not title or not KEY:return
 with LOCK:
  if (page not in CACHE or (CACHE[page].get('estado')=='pronto' and CACHE[page].get('versao',0)<2)) and (page not in QUEUE or prioridade):
   QUEUE[page]=(title,0 if prioridade else 1,time.time())
 WAKE.set()

def resultado(page):
 with LOCK:
  info=CACHE.get(page,{'estado':'pendente'}).copy()
  if info.get('estado')=='pronto' and info.get('versao',0)<2: return {'estado':'pendente'}
  return info

def enriquecer(items):
 with LOCK: current=CACHE.copy()
 seen=set()
 for x in items:
  page=x['pagina'];info=current.get(page)
  if info and info.get('imagem'):x['imagem']=info['imagem']
  if info:
   for k in ('nota','generos','genero_ids','duracao','data','tipo'):x[k]=info.get(k)
  if (not info or (info.get('estado')=='pronto' and info.get('versao',0)<2)) and page not in seen:
   agendar(page,x['nome']);seen.add(page)
 return items

def trabalhar():
 while not STOP.is_set():
  with LOCK:
   item=min(QUEUE.items(),key=lambda x:(x[1][1],x[1][2])) if QUEUE else None
   if item: QUEUE.pop(item[0],None)
  if not item:
   WAKE.wait(10);WAKE.clear();continue
  page,(title,_,__)=item
  with LOCK:
   if page in CACHE and (CACHE[page].get('estado')!='pronto' or CACHE[page].get('versao',0)>=2):continue
  try:
   dados=consultar(title)
   with closing(db()) as c:c.execute('INSERT OR REPLACE INTO titulos VALUES (?,?,?)',(page,json.dumps(dados,ensure_ascii=False),time.time()));c.commit()
   with LOCK:CACHE[page]=dados
  except Exception:
   with LOCK:QUEUE[page]=(title,1,time.time()+60)
   STOP.wait(15)
