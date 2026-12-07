"""Indexação inicial e retomável do catálogo AnimeFire, sem baixar vídeos."""
import importacoes
import json,msvcrt,sys,time,traceback
from contextlib import closing
from pathlib import Path
import animefire_catalogo as cat
ROOT=Path(__file__).resolve().parent
lock=(ROOT/'animefire_importacao.lock').open('a+b')
try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
except OSError:print('Já existe uma indexação AnimeFire em execução.',flush=True);sys.exit(1)
def log(*args):print(time.strftime('%Y-%m-%d %H:%M:%S'),*args,flush=True)
def processar(aid):
 importacoes.aguardar("animefire")
 try:
  title=cat.atualizar(aid);log('Indexado:',title['nome'],'| episódios:',title['total'])
 except Exception as e:
  with closing(cat.db()) as c:c.execute("UPDATE titulos SET estado='erro',erro=? WHERE id=?",(str(e)[:300],aid));c.commit()
  log('Erro no título',aid,';',str(e)[:200])
 time.sleep(1)
def main():
 importacoes.aguardar("animefire")
 log('Iniciando indexação AnimeFire; vídeos não serão baixados.')
 first=cat.get('/animes?page=1&v=3');last=int(first['meta']['last_page']);total=first['meta']['total']
 log('Catálogo:',total,'títulos;',last,'páginas.')
 for page in range(1,last+1):
  importacoes.aguardar("animefire")
  with closing(cat.db()) as c:done=c.execute('SELECT 1 FROM paginas WHERE numero=?',(page,)).fetchone()
  if done:continue
  try:
   data=first if page==1 else cat.get('/animes?page='+str(page)+'&v=3')
   for x in data['data']:cat.summary_to_pending(x)
   log('Página',page,'de',last,'| títulos encontrados:',len(data['data']))
   for x in data['data']:
    with closing(cat.db()) as c:r=c.execute('SELECT estado FROM titulos WHERE id=?',(x['id'],)).fetchone()
    if r and r[0]=='pendente':processar(x['id'])
   with closing(cat.db()) as c:c.execute('INSERT OR IGNORE INTO paginas VALUES(?)',(page,));c.commit()
  except Exception as e:
   log('Erro na página',page,':',str(e)[:200],'; retomará na próxima execução.')
   time.sleep(30)
 while True:
  with closing(cat.db()) as c:
   failed=c.execute("SELECT id FROM titulos WHERE estado='erro'").fetchall()
   missing=[i for i in range(1,last+1) if not c.execute('SELECT 1 FROM paginas WHERE numero=?',(i,)).fetchone()]
   ok=c.execute("SELECT count(*) FROM titulos WHERE estado='ok'").fetchone()[0]
  if missing:
   log('Páginas pendentes:',len(missing),'| nova tentativa em 5 minutos.')
   time.sleep(300)
   return main()
  if not failed:break
  log('Indexados:',ok,'| títulos com erro:',len(failed),'| nova tentativa em 5 minutos.')
  time.sleep(300)
  for (aid,) in failed:processar(aid)
 log('Indexação finalizada; títulos indexados:',ok,'| páginas pendentes:',len(missing))
if __name__=='__main__':
 try:main()
 except Exception as e:log('Indexação interrompida:',e);traceback.print_exc();sys.exit(1)
