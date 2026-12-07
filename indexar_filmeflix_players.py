"""Indexa players anunciados nas páginas FilmeFlix, sem baixar vídeos."""
import importacoes
import msvcrt,sqlite3,time,urllib.parse
from pathlib import Path
import coletar_filmeflix as catalogo
import filmeflix_extrator as ex
ROOT=Path(__file__).resolve().parent
INTERVALO=2.0
ultimo=0.0

def log(*a):print(time.strftime('%Y-%m-%d %H:%M:%S'),*a,flush=True)
def esperar():
 global ultimo
 atraso=INTERVALO-(time.monotonic()-ultimo)
 if atraso>0:time.sleep(atraso)
 ultimo=time.monotonic()

def indexar(url):
 esperar();opcoes=ex.opcoes(url);players=[];falhas=[]
 if not opcoes:raise ValueError('Nenhuma opção de player encontrada; será verificada novamente.')
 for option in opcoes:
  try:
   esperar();embed=ex.embed_player(url,option,verificar=False);host=urllib.parse.urlsplit(embed).hostname
   provedor='AbyssPlayer' if host=='player.abyssplayer.com' else 'Vidmoly' if host in ('vidmoly.org','www.vidmoly.org') else ''
   if provedor:players.append((url,option['numero'],provedor,option.get('nome','')))
  except ValueError as e:
   if 'não é suportado' not in str(e):falhas.append(str(e)[:200])
  except Exception as e:falhas.append(type(e).__name__+': '+str(e)[:160])
 if falhas:raise RuntimeError('; '.join(falhas))
 with catalogo.db() as c:
  c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM players WHERE url=?',(url,));c.executemany('INSERT INTO players VALUES(?,?,?,?)',players)
  c.execute("INSERT OR REPLACE INTO players_verificados VALUES (?,'ok',?,'')",(url,time.time()))
 return players

def main():
 with (ROOT/'indexar_filmeflix_players.lock').open('a+b') as lock:
  lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
  try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:log('A indexação de players já está em execução.');return
  try:
   while True:
    importacoes.aguardar("filmeflix")
    with catalogo.db() as c:
     lista=c.execute("SELECT url FROM (SELECT url,pagina FROM episodios UNION SELECT pagina AS url,pagina FROM titulos WHERE tipo='movie') p WHERE NOT EXISTS(SELECT 1 FROM players_verificados v WHERE v.url=p.url AND (v.estado='ok' OR v.atualizado>?)) ORDER BY CASE WHEN pagina LIKE '%/ilhados-com-a-sogra/%' THEN 0 ELSE 1 END,url",(time.time()-3600,)).fetchall()
    if not lista:
     log('Sem páginas pendentes; verificando novidades novamente em uma hora.');time.sleep(3600);continue
    log('Páginas a verificar:',len(lista))
    for i,(url,) in enumerate(lista,1):
     importacoes.aguardar("filmeflix")
     try:
      players=indexar(url);log(f'[{i}/{len(lista)}] {url} | players:',', '.join(p[2] for p in players) or 'nenhum suportado')
     except Exception as e:
      msg=type(e).__name__+': '+str(e)[:200]
      with catalogo.db() as c:c.execute("INSERT INTO players_verificados VALUES (?,'erro',?,?) ON CONFLICT(url) DO UPDATE SET estado=CASE WHEN players_verificados.estado='ok' THEN 'ok' ELSE 'erro' END,atualizado=excluded.atualizado,erro=excluded.erro",(url,time.time(),msg))
      log(f'[{i}/{len(lista)}] {url} | erro:',msg)
  finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
if __name__=='__main__':main()
