"""Importa notas oficiais IMDb e identifica títulos TMDB em segundo plano."""
import gzip,json,msvcrt,re,sqlite3,sys,time,urllib.parse,urllib.request,urllib.error
from contextlib import closing
from pathlib import Path
import imdb_dados,tmdb_dados,catalogo_celular
ROOT=Path(__file__).resolve().parent
def log(*args):print(time.strftime('%Y-%m-%d %H:%M:%S'),*args,flush=True)
def atualizar_notas():
 log('Baixando e importando as notas oficiais do IMDb...')
 request=urllib.request.Request('https://datasets.imdbws.com/title.ratings.tsv.gz',headers={'User-Agent':'CatalogoPessoal/1.0'})
 with urllib.request.urlopen(request,timeout=90) as response, gzip.GzipFile(fileobj=response) as compressed, closing(imdb_dados.db()) as c:
  c.execute('DROP TABLE IF EXISTS notas_novas');c.execute('CREATE TABLE notas_novas (imdb_id TEXT PRIMARY KEY, nota REAL NOT NULL, votos INTEGER NOT NULL)');c.commit()
  header=compressed.readline()
  if header.strip()!=b'tconst\taverageRating\tnumVotes':raise ValueError('Formato do arquivo de notas inesperado')
  batch=[];total=0
  for row in compressed:
   parts=row.decode('utf8').strip().split('\t')
   if len(parts)!=3 or not re.fullmatch(r'tt[0-9]+',parts[0]):continue
   batch.append((parts[0],float(parts[1]),int(parts[2])))
   if len(batch)>=10000:c.executemany('INSERT INTO notas_novas VALUES(?,?,?)',batch);total+=len(batch);batch.clear();c.commit()
  if batch:c.executemany('INSERT INTO notas_novas VALUES(?,?,?)',batch);total+=len(batch);c.commit()
  if total<100000:raise ValueError('Arquivo de notas incompleto')
  c.execute('BEGIN IMMEDIATE');c.execute('DROP TABLE notas');c.execute('ALTER TABLE notas_novas RENAME TO notas')
  c.execute('CREATE TABLE IF NOT EXISTS atualizacao_estado(chave TEXT PRIMARY KEY, valor REAL NOT NULL)')
  c.execute("INSERT OR REPLACE INTO atualizacao_estado VALUES ('notas',?)",(time.time(),));c.commit()
 log('Notas IMDb importadas:',total)
 try:
  economizado=imdb_dados.compactar_se_necessario()
  if economizado:log(f'Banco IMDb compactado: {economizado/1024**2:.1f} MiB recuperados.')
 except (OSError,sqlite3.Error) as exc:log('Compactação IMDb adiada:',str(exc)[:160])
def localizar(d):
 titulo=d.get('titulo') or '';tipo=d.get('tipo');data=d.get('data') or ''
 if not titulo or tipo not in ('movie','tv'):return None
 result=tmdb_dados.buscar('/search/'+tipo,{'query':titulo,'language':'pt-BR','include_adult':'false'})
 alvo=tmdb_dados.normal(titulo);candidatos=[]
 for x in result.get('results',[]):
  nomes=[x.get('title'),x.get('original_title'),x.get('name'),x.get('original_name')]
  if not any(n and tmdb_dados.normal(n)==alvo for n in nomes):continue
  dt=x.get('release_date') if tipo=='movie' else x.get('first_air_date')
  if data and (not dt or dt[:4]!=data[:4]):continue
  candidatos.append(x)
 if len(candidatos)!=1:return None
 ids=tmdb_dados.buscar('/'+tipo+'/'+str(candidatos[0]['id'])+'/external_ids',{})
 imdb=ids.get('imdb_id')
 return imdb if imdb and re.fullmatch(r'tt[0-9]+',imdb) else None
def main():
 keyfile=ROOT/'tmdb_credenciais.dat'
 if not keyfile.exists():raise RuntimeError('Credencial TMDB não encontrada')
 tmdb_dados.KEY=catalogo_celular.dpapi(keyfile.read_bytes(),False).decode('utf8')
 with closing(imdb_dados.db()) as c:
  c.execute('CREATE TABLE IF NOT EXISTS atualizacao_estado(chave TEXT PRIMARY KEY, valor REAL NOT NULL)');c.commit()
  count=c.execute('SELECT count(*) FROM notas').fetchone()[0]
  ultima=c.execute("SELECT valor FROM atualizacao_estado WHERE chave='notas'").fetchone()
 next_update=(ultima[0]+7*86400) if ultima and count>=100000 else 0
 while True:
  if time.time()>=next_update:
   try:atualizar_notas();next_update=time.time()+7*86400
   except Exception as e:log('Erro ao atualizar notas:',type(e).__name__,str(e)[:200]);next_update=time.time()+3600
  with closing(imdb_dados.db()) as c:done={p:t for p,t in c.execute('SELECT pagina,titulo FROM vinculos')}
  pending=[]
  with closing(sqlite3.connect(tmdb_dados.DB,timeout=30)) as c:
   for page,raw in c.execute('SELECT pagina,dados FROM titulos'):
    try:d=json.loads(raw)
    except ValueError:continue
    if d.get('estado')!='pronto':continue
    campos={k:d.get(k) for k in ('titulo','tipo','data')}
    fingerprint=json.dumps(list(campos.values()),ensure_ascii=False)
    if done.get(page)!=fingerprint:pending.append((page,campos,fingerprint))
  del done
  log('Títulos aguardando identificação:',len(pending))
  for page,d,fp in pending:
   if time.time()>=next_update:break
   try:
    imdb=localizar(d)
    with closing(imdb_dados.db()) as c:c.execute('INSERT OR REPLACE INTO vinculos VALUES(?,?,?,?,?)',(page,imdb,'ok' if imdb else 'nao_encontrado',fp,time.time()));c.commit()
    log(('IMDb encontrado:' if imdb else 'Sem correspondência segura:'),d.get('titulo',''))
   except Exception as e:
    log('Erro temporário ao consultar TMDB; tentativa posterior:',type(e).__name__)
    time.sleep(30)
  time.sleep(60)
if __name__=='__main__':
 lock=(ROOT/'imdb_indexacao.lock').open('a+b')
 try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
 except OSError:print('Indexação IMDb já está em execução.',flush=True);sys.exit(1)
 try:main()
 except Exception as e:log('Processo interrompido:',type(e).__name__,str(e)[:200]);sys.exit(1)
