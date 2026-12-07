"""Reavalia uma vez as páginas sem fonte do relatório, com retomada segura."""
import importacoes
import csv,json,msvcrt,sqlite3,time,urllib.parse
from pathlib import Path
from urllib.robotparser import RobotFileParser
import coletar_torrents as planeta
import coletar_baixetorrent as baixe
import coletar_animestorrents as anime
import coletar_torrentfilmeshd as hd
import coletar_filmeflix as filmeflix
import animefire_catalogo as animefire
import deduplicar

ROOT=Path(__file__).resolve().parent
QUEUE=ROOT/'reimportacao_pendentes.sqlite3'
SOURCE=ROOT/'relatorio_importacoes'/'paginas_para_revisao.csv'
CAT=ROOT/'progresso_torrents.sqlite3'
MODS={'BaixeTorrent':(baixe,'baixe'),'AnimesTorrents':(anime,'anime'),'Torrent Filmes HD':(hd,'torrenthd')}
ROBOTS={}

def log(*a):print(time.strftime('%Y-%m-%d %H:%M:%S'),*a,flush=True)
def queue():
 c=sqlite3.connect(QUEUE,timeout=60);c.execute('CREATE TABLE IF NOT EXISTS fila(fonte TEXT NOT NULL,url TEXT NOT NULL,estado TEXT NOT NULL DEFAULT "pendente",detalhe TEXT NOT NULL DEFAULT "",PRIMARY KEY(fonte,url))');return c

def init():
 with SOURCE.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f,delimiter=';'))
 with queue() as q:
  q.executemany('INSERT OR IGNORE INTO fila(fonte,url) VALUES (?,?)',[(r['fonte'],r['url']) for r in rows])

def robot(fonte):
 if fonte in ROBOTS:return ROBOTS[fonte]
 if fonte=='Planeta Filmes':
  planeta.intervalo_requisicao=2
  r=RobotFileParser();r.parse(planeta.fetch(urllib.parse.urljoin(planeta.BASE,'robots.txt')).decode('utf8','replace').splitlines())
 else:r=MODS[fonte][0].robot()
 ROBOTS[fonte]=r;return r

def gravar(db,url,fonte,title,image,variants,opts=None):
 db.execute('BEGIN IMMEDIATE')
 if db.execute('SELECT 1 FROM links WHERE pagina=? LIMIT 1',(url,)).fetchone():db.rollback();return 0,'já indexada; ignorada'
 valid=set(deduplicar.filtrar(db,url,[v[0] for v in variants],fonte));added=0;seen=set()
 db.execute('INSERT OR IGNORE INTO paginas(url,concluida) VALUES (?,1)',(url,))
 if title:db.execute('INSERT INTO detalhes VALUES (?,?,?) ON CONFLICT(pagina) DO UPDATE SET titulo=excluded.titulo,imagem=excluded.imagem',(url,title,image))
 for i,(link,idioma,qualidade,tamanho,label) in enumerate(variants):
  if link not in valid or link in seen:continue
  seen.add(link);db.execute('INSERT OR IGNORE INTO links VALUES (?,?)',(url,link));added+=1
  if opts and link in opts:
   group,index,qualidade,formato,tamanho=opts[link]
  else:group=(idioma.lower().replace(' ','_') if idioma else 'sem_idioma');index=str(i);formato=label
  db.execute('INSERT OR IGNORE INTO opcoes VALUES (?,?,?,?,?,?,?)',(url,group,index,link,qualidade,formato,tamanho))
 db.commit();return added,f'encontrados: {len(variants)}; adicionados: {added}; repetidos ou removidos: {len(variants)-added}'

def torrent(url,fonte):
 with sqlite3.connect(CAT,timeout=60) as db:
  if db.execute('SELECT 1 FROM links WHERE pagina=? LIMIT 1',(url,)).fetchone():return 'já indexada; ignorada'
  r=robot(fonte)
  if not r.can_fetch(planeta.AGENT,url):raise ValueError('Bloqueado por robots.txt')
  if fonte=='Planeta Filmes':
   p=planeta.Links();p.feed(planeta.fetch(url).decode('utf8','replace'));opts={}
   for post,group,index,qualidade,formato,tamanho in set(p.buttons):
    data=urllib.parse.urlencode({'action':'lumen_dl_reveal','post_id':post,'group':group,'kind':'download','index':index}).encode()
    ajax=urllib.parse.urljoin(planeta.BASE,'wp-admin/admin-ajax.php')
    if not r.can_fetch(planeta.AGENT,ajax):raise ValueError('Revelação bloqueada por robots.txt')
    result=json.loads(planeta.fetch(ajax,data));link=result.get('data',{}).get('url','') if result.get('success') else ''
    if planeta.torrent(link):p.links.add(link);opts[link]=(group,index,qualidade,formato,tamanho)
    elif not link:raise ValueError('Origem não retornou o link solicitado')
   variants=[(link,'','','','') for link in sorted(p.links)];title=p.titulo.strip();image=p.imagem
   src='planeta'
  else:
   mod,src=MODS[fonte];p=mod.Post();p.feed(mod.obter(url,r).decode('utf8','replace'))
   if not p.title:raise ValueError('Título não encontrado')
   variants=p.variants;title=p.title;image=p.image;opts=None
  added,msg=gravar(db,url,src,title,image,variants,opts)
  if added:planeta.export(db)
  return msg

def executar(fonte,url):
 if fonte=='AnimeFire':
  aid=animefire.slug_id(url)
  with sqlite3.connect(animefire.DB,timeout=30) as c:
   if c.execute('SELECT 1 FROM episodios WHERE anime_id=? LIMIT 1',(aid,)).fetchone():return 'já possui episódios; ignorada'
  result=animefire.atualizar(aid);time.sleep(2)
  return 'episódios indexados: '+str(result.get('total',0))
 if fonte=='FilmeFlix':
  with filmeflix.db() as db:
   if db.execute('SELECT 1 FROM episodios WHERE pagina=? LIMIT 1',(url,)).fetchone():return 'já possui episódios; ignorada'
  return 'episódios adicionados: '+str(filmeflix.indexar(url,'tv'))
 return torrent(url,fonte)

def main():
 init()
 with queue() as q:
  total=q.execute('SELECT count(*) FROM fila').fetchone()[0]
  log('Reimportação iniciada; páginas:',total)
  while True:
   importacoes.aguardar("pendentes")
   pausas=importacoes.pausadas()
   fontes={"AnimeFire":"animefire","FilmeFlix":"filmeflix","BaixeTorrent":"baixe","AnimesTorrents":"anime","Torrent Filmes HD":"torrenthd","Planeta Filmes":"planeta"}
   candidatos=q.execute("SELECT fonte,url FROM fila WHERE estado='pendente' ORDER BY CASE fonte WHEN 'AnimeFire' THEN 0 WHEN 'FilmeFlix' THEN 1 WHEN 'BaixeTorrent' THEN 2 WHEN 'AnimesTorrents' THEN 3 WHEN 'Torrent Filmes HD' THEN 4 ELSE 5 END,rowid").fetchall()
   if not candidatos:break
   row=next((r for r in candidatos if fontes.get(r[0]) not in pausas),None)
   if row is None:
    time.sleep(1);continue
   fonte,url=row;done=q.execute("SELECT count(*) FROM fila WHERE estado<>'pendente'").fetchone()[0]
   log(f'[{done+1}/{total}] {fonte} | {url}')
   try:result=executar(fonte,url);status='concluida'
   except Exception as e:result=type(e).__name__+': '+str(e)[:400];status='erro'
   with q:q.execute('UPDATE fila SET estado=?,detalhe=? WHERE fonte=? AND url=?',(status,result,fonte,url))
   log(result)
  log('Rodada finalizada:',dict(q.execute('SELECT estado,count(*) FROM fila GROUP BY estado')))

if __name__=='__main__':
 with (ROOT/'reimportacao_pendentes.lock').open('a+b') as lock:
  lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
  try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:log('Reimportação já está em execução.')
  else:
   try:main()
   finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
