"""Busca de metadados TMDB com cache local e processamento em segundo plano."""
import difflib,json,re,sqlite3,threading,time,unicodedata,urllib.parse,urllib.request,urllib.error
from pathlib import Path
from contextlib import closing
ROOT=Path(__file__).resolve().parent
DB=ROOT/'tmdb_cache.sqlite3'
LOCK=threading.Lock(); STOP=threading.Event(); WAKE=threading.Event(); CACHE={}; QUEUE={}; KEY=''; NEXT=0.0
CHAVES_RESUMO = ('estado','versao','rc_versao','rc_consulta','tmdb_id','imdb_id',
                'sinopse','imagem','imagem_fundo','titulo','titulo_original','tipo','nota',
                'generos','genero_ids','duracao','data')


def resumir(dados):
 resumo={k:dados[k] for k in CHAVES_RESUMO if k in dados}
 if dados.get('elenco'):
  resumo['elenco_busca']=tuple((a.get('nome',''),a.get('personagem',''))
                              for a in dados['elenco'] if isinstance(a,dict))
 return resumo

def db():
 c=sqlite3.connect(DB,timeout=20)
 c.execute('CREATE TABLE IF NOT EXISTS titulos(pagina TEXT PRIMARY KEY, dados TEXT NOT NULL, atualizado REAL NOT NULL)')
 return c

def iniciar(key):
 global KEY
 KEY=key
 with closing(db()) as c:
  for page,data in c.execute('SELECT pagina,dados FROM titulos'):
   try:CACHE[page]=resumir(json.loads(data))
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

def consultar(titulo,tipo_esperado=None,imdb_id=None,idioma='pt-BR'):
 nome,ano,serie=preparar(titulo)
 if not nome:return {'estado':'nao_encontrado'}
 if imdb_id:
  resultado=buscar('/find/'+imdb_id,{'external_source':'imdb_id','language':'pt-BR'})
  resposta={'results':[dict(x,media_type='movie') for x in resultado.get('movie_results',[])]}
 elif idioma=='en-US' and tipo_esperado=='movie':
  params={'query':nome,'language':idioma,'include_adult':'false'}
  if ano:params['primary_release_year']=ano
  resultado=buscar('/search/movie',params)
  resposta={'results':[dict(x,media_type='movie') for x in resultado.get('results',[])]}
 else:
  resposta=buscar('/search/multi',{'query':nome,'language':'pt-BR','include_adult':'false'})
 candidatos=[]
 for x in resposta.get('results',[]):
  tipo=x.get('media_type');
  if tipo not in ('movie','tv') or (serie and tipo!='tv'):continue
  if tipo_esperado and tipo!=tipo_esperado:continue
  if imdb_id:
   candidatos.append((1,x))
   continue
  nomes=[x.get('title',''),x.get('original_title',''),x.get('name',''),x.get('original_name','')]
  alvo=normal(nome);score=max((difflib.SequenceMatcher(None,alvo,normal(n)).ratio() for n in nomes if n),default=0)
  date=x.get('release_date') if tipo=='movie' else x.get('first_air_date')
  ano_tmdb=int(date[:4]) if date and date[:4].isdigit() else None
  if ano and ano_tmdb and not serie and abs(ano-ano_tmdb)>1:continue
  if tipo_esperado and ano and ano_tmdb!=ano:continue
  if score>=(0.99 if tipo_esperado else 0.90):candidatos.append((score,x))
 if not candidatos:return {'estado':'nao_encontrado'}
 candidatos.sort(key=lambda z:z[0],reverse=True)
 if len(candidatos)>1 and candidatos[0][0]-candidatos[1][0]<0.02 and candidatos[0][1]['id']!=candidatos[1][1]['id']:
  if tipo_esperado:return {'estado':'nao_encontrado'}
  first,second=candidatos[0][1],candidatos[1][1]
  if not (candidatos[0][0]>=0.99 and first.get('popularity',0)>5*max(1,second.get('popularity',0)) and first.get('vote_count',0)>=30):return {'estado':'nao_encontrado'}
 x=candidatos[0][1];tipo=x['media_type']
 d=buscar('/'+tipo+'/'+str(x['id']),{'language':'pt-BR','append_to_response':'credits,external_ids' if tipo_esperado else 'credits'})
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
 return {'estado':'pronto','versao':2,'tmdb_id':x['id'],'imdb_id':d.get('imdb_id') or (d.get('external_ids') or {}).get('imdb_id'),'sinopse':d.get('overview',''),'imagem':img(d.get('poster_path'),'w500'),'imagem_fundo':img(d.get('backdrop_path'),'w780'),'elenco':elenco,'titulo':d.get('title') or d.get('name',''),'titulo_original':d.get('original_title') or d.get('original_name',''),'fonte':'TMDB','tipo':tipo,'nota':d.get('vote_average') if d.get('vote_count',0)>0 else None,'generos':[g.get('name','') for g in genres],'genero_ids':[g.get('id') for g in genres],'duracao':d.get('runtime') if tipo=='movie' else None,'data':d.get('release_date') or d.get('first_air_date') or '', 'episodios':episodios}

def agendar(page,title,prioridade=False,tipo_esperado=None,imdb_id=None):
 if not page or not title or not KEY:return
 if page.startswith('rc-meta:') or page.startswith('https://drive.google.com/file/d/'):
  if tipo_esperado not in ('movie','tv'):return
  consulta=[title,tipo_esperado]+([imdb_id] if imdb_id else [])
  with LOCK:
   info=CACHE.get(page,{})
   if info.get('rc_versao')==1 and info.get('rc_consulta')==consulta:return
   CACHE.pop(page,None)
   anterior=QUEUE.get(page)
   alvo=(tipo_esperado,)+((imdb_id,) if imdb_id else ())
   if anterior is None or anterior[0]!=title or anterior[3:]!=alvo or (prioridade and anterior[1]!=0):
    QUEUE[page]=(title,0 if prioridade else 1,time.time(),*alvo)
  WAKE.set()
  return
 with LOCK:
  if (page not in CACHE or (CACHE[page].get('estado')=='pronto' and CACHE[page].get('versao',0)<2)) and (page not in QUEUE or prioridade):
   QUEUE[page]=(title,0 if prioridade else 1,time.time())
 WAKE.set()

def resumo(page):
 with LOCK:
  info=CACHE.get(page,{'estado':'pendente'}).copy()
  if info.get('estado')=='pronto' and info.get('versao',0)<2: return {'estado':'pendente'}
  return info


def resultado(page):
 info=resumo(page)
 if info.get('estado')!='pronto':return info
 with closing(db()) as c:
  row=c.execute('SELECT dados FROM titulos WHERE pagina=?',(page,)).fetchone()
 if row:
  try:return json.loads(row[0])
  except ValueError:pass
 return info

def enriquecer(items):
 with LOCK: current=CACHE.copy()
 seen=set()
 for x in items:
  page=x['pagina'];info=current.get(page)
  if info and info.get('imagem'):x['imagem']=info['imagem']
  if info:
   for k in ('nota','generos','genero_ids','duracao','data','tipo'):x[k]=info.get(k)
   if x.get('manual_drive'):
    x['tipo']='movie';x['imdb_id']=info.get('imdb_id')
  if (not info or (info.get('estado')=='pronto' and info.get('versao',0)<2)) and page not in seen:
   if x.get('manual_drive'):
    agendar(page,x['nome'],prioridade=True,tipo_esperado='movie',imdb_id=x.get('manual_imdb'))
   else:agendar(page,x['nome'])
   seen.add(page)
 return items

def trabalhar():
 while not STOP.is_set():
  with LOCK:
   item=min(QUEUE.items(),key=lambda x:(x[1][1],x[1][2])) if QUEUE else None
   if item: QUEUE.pop(item[0],None)
  if not item:
   WAKE.wait(10);WAKE.clear();continue
  page,job=item
  title,_,__=job[:3]
  tipo_esperado=job[3] if len(job)>3 else None
  imdb_id=job[4] if len(job)>4 else None
  consulta=[title,tipo_esperado]+([imdb_id] if imdb_id else [])
  with LOCK:
   if tipo_esperado:
    info=CACHE.get(page,{})
    if info.get('rc_versao')==1 and info.get('rc_consulta')==consulta:continue
   elif page in CACHE and (CACHE[page].get('estado')!='pronto' or CACHE[page].get('versao',0)>=2):continue
  try:
   dados=consultar(title,tipo_esperado,imdb_id) if imdb_id else consultar(title,tipo_esperado) if tipo_esperado else consultar(title)
   if page.startswith('https://drive.google.com/file/d/') and not imdb_id and dados.get('estado')=='nao_encontrado':
    dados=consultar(title,'movie',idioma='en-US')
   if tipo_esperado:dados.update(rc_versao=1,rc_consulta=consulta)
   with closing(db()) as c:c.execute('INSERT OR REPLACE INTO titulos VALUES (?,?,?)',(page,json.dumps(dados,ensure_ascii=False),time.time()));c.commit()
   with LOCK:CACHE[page]=resumir(dados)
  except Exception:
   with LOCK:
    if page not in QUEUE:QUEUE[page]=(title,1,time.time()+60,*job[3:])
   STOP.wait(15)
