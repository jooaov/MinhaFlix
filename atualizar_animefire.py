"""Sincroniza somente títulos inéditos da lista de lançamentos do AnimeFire."""
import importacoes
import re,time
from contextlib import closing
from pathlib import Path
import animefire_catalogo as catalogo

LOG=Path(__file__).resolve().parent/'atualizacoes_animefire.log'

def log(message):
 line=time.strftime('%Y-%m-%d %H:%M:%S')+' '+message+'\n'
 with LOG.open('a',encoding='utf-8') as f:f.write(line)

def verificar(stop=None):
 if importacoes.pausada("animefire"):return {"novos":0,"falhas":0,"mensagem":"Importação pausada"}
 response=catalogo.get('/animes/lancamentos?v=3')
 data=response.get('data')
 if not isinstance(data,dict) or not isinstance(data.get('animes'),list):
  raise ValueError('Resposta inválida da lista de lançamentos do AnimeFire')
 lancamentos=data['animes']
 ids=[]; vistos=set()
 for item in lancamentos:
  if not isinstance(item,dict):continue
  aid=item.get('id')
  if isinstance(aid,str) and re.fullmatch(r'[A-Za-z0-9_-]+',aid) and aid not in vistos:
   vistos.add(aid);ids.append(aid)
 if lancamentos and not ids:raise ValueError('Nenhum identificador válido na lista de lançamentos')
 with closing(catalogo.db()) as db:
  ja={row[0]:row[1] for row in db.execute('SELECT id,estado FROM titulos')}
 # Pending entries belong to the initial importer; retry prior failures on future checks.
 novos=[aid for aid in ids if aid not in ja or ja[aid]=='erro']
 log('Lançamentos: %d; já indexados ou pendentes: %d; a verificar: %d.'%(len(ids),len(ids)-len(novos),len(novos)))
 concluidos=0; falhas=0
 for aid in novos:
  if (stop and stop.is_set()) or importacoes.pausada("animefire"):break
  try:
   # The initial import may have indexed the title after the snapshot.
   with closing(catalogo.db()) as db:row=db.execute('SELECT estado FROM titulos WHERE id=?',(aid,)).fetchone()
   if row and row[0] in ('ok','pendente'):continue
   title=catalogo.atualizar(aid)
   concluidos+=1;log('Novo título: %s; episódios: %d.'%(title['nome'],title['total']))
  except Exception as exc:
   falhas+=1;log('Falha no título %s: %s'%(aid,str(exc)[:250]))
  if stop:stop.wait(1)
  else:time.sleep(1)
 message='%d novo(s) título(s) indexado(s)'%concluidos
 if falhas:message+='; %d falha(s), nova tentativa na próxima verificação'%falhas
 log(message+'.')
 return {'novos':concluidos,'falhas':falhas,'mensagem':message}
