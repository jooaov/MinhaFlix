"""Mostra progresso da busca de dados TMDB no catálogo."""
import argparse,json,sqlite3,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def snapshot():
 with sqlite3.connect(ROOT/'progresso_torrents.sqlite3',timeout=30) as c:
  urls={r[0] for r in c.execute('SELECT DISTINCT pagina FROM links')}
 with sqlite3.connect(ROOT/'tmdb_cache.sqlite3',timeout=30) as c:
  rows=c.execute('SELECT pagina,dados,atualizado FROM titulos').fetchall()
 done=matched=unmatched=0; recent=[]; now=time.time()
 for page,raw,ts in rows:
  if page not in urls:continue
  try:d=json.loads(raw)
  except ValueError:continue
  ready=(d.get('estado')!='pronto' or d.get('versao',0)>=2)
  if not ready:continue
  done+=1
  if d.get('estado')=='pronto':matched+=1
  else:unmatched+=1
  if ts>=now-300:recent.append(ts)
 total=len(urls);remaining=max(0,total-done)
 elapsed=min(300,now-min(recent)) if recent else 0
 speed=len(recent)/elapsed if elapsed>=30 and len(recent)>=5 else 0
 print(time.strftime('%d/%m/%Y %H:%M:%S'))
 print(f'Concluídos: {done}/{total} ({done*100/total if total else 0:.1f}%)')
 print(f'  Com dados encontrados: {matched} | Sem correspondência: {unmatched}')
 print(f'Pendentes: {remaining}')
 if speed:
  secs=remaining/speed
  print(f'Ritmo recente: {speed*60:.1f} títulos/minuto | Estimativa: {int(secs//3600)}h {int(secs%3600//60)}min')
 else:print('Estimativa indisponível: ainda não há atividade recente suficiente.')
 print('Estimativa variável: depende da rede, das respostas do TMDB e de o servidor continuar aberto. Novas importações aumentam o total.')

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--acompanhar',action='store_true');args=ap.parse_args()
 while True:
  snapshot()
  if not args.acompanhar:break
  print('Atualizando a cada 15 segundos; Ctrl+C encerra apenas a visualização.\n',flush=True)
  time.sleep(15)
if __name__=='__main__':
 try:main()
 except KeyboardInterrupt:print('\nAcompanhamento encerrado.')
