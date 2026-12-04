"""Índice gradual de produções associadas a plataformas no TMDB.

Redes e produtoras são uma aproximação de originais, não prova de exclusividade.
"""
import json, msvcrt, sqlite3, threading, time
from contextlib import closing
from pathlib import Path
import catalogo_grupos
import tmdb_dados

DB = Path(__file__).resolve().parent / 'streaming_originais.sqlite3'
PLATAFORMAS = {
    'netflix': ('Netflix', 213, 178464),
    'prime': ('Prime Video', 1024, 20580),
    'disney': ('Disney+', 2739, 322033),
    'apple': ('Apple TV+', 2552, 194232),
    'max': ('Max', 3186, 158691),
}
LOCK = threading.RLock()
RUNNING = set()
ERROS = {}

def log(*args):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *args, flush=True)

def obter_lock(plataforma):
    lock=(DB.parent / ('streaming_'+plataforma+'.lock')).open('a+b')
    lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:lock.close();return None
    return lock

def em_execucao(plataforma):
    with LOCK:
        if plataforma in RUNNING:return True
    lock=obter_lock(plataforma)
    if not lock:return True
    lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1);lock.close()
    return False

def db():
    c = sqlite3.connect(DB, timeout=30)
    c.execute('CREATE TABLE IF NOT EXISTS obras (plataforma TEXT, tipo TEXT, id INTEGER, nomes TEXT, ano TEXT, PRIMARY KEY(plataforma,tipo,id))')
    c.execute('CREATE TABLE IF NOT EXISTS progresso (plataforma TEXT, tipo TEXT, pagina INTEGER, total INTEGER, atualizado REAL, PRIMARY KEY(plataforma,tipo))')
    return c

def lista():
    return [{'id': k, 'nome': v[0]} for k, v in PLATAFORMAS.items()]

def iniciar(plataforma):
    if plataforma not in PLATAFORMAS: raise ValueError('Streaming inválido')
    if em_execucao(plataforma):return
    with LOCK:
        if plataforma in RUNNING: return
        with closing(db()) as c:
            rows=c.execute('SELECT tipo,pagina,total,atualizado FROM progresso WHERE plataforma=?',(plataforma,)).fetchall()
        if len(rows)==2 and all(p>=t and time.time()-updated<7*86400 for _,p,t,updated in rows): return
        RUNNING.add(plataforma); ERROS.pop(plataforma,None)
        threading.Thread(target=coletar,args=(plataforma,),daemon=True).start()

def coletar(plataforma):
    lock=obter_lock(plataforma)
    try:
        if not lock:return
        if not tmdb_dados.KEY: raise RuntimeError('Chave do TMDB indisponível')
        _, rede, empresa = PLATAFORMAS[plataforma]
        log('Iniciando',PLATAFORMAS[plataforma][0])
        for tipo, parametro, ident in [('tv','with_networks',rede),('movie','with_companies',empresa)]:
            with closing(db()) as c:
                row=c.execute('SELECT pagina,total,atualizado FROM progresso WHERE plataforma=? AND tipo=?',(plataforma,tipo)).fetchone()
            page=(row[0]+1) if row and row[0]<row[1] else 1
            if row and row[0]>=row[1] and time.time()-row[2]<7*86400: continue
            while page<=500:
                result=tmdb_dados.buscar('/discover/'+tipo,{parametro:str(ident),'page':page,'language':'pt-BR','sort_by':'popularity.desc','include_adult':'false'})
                total=min(500,max(1,int(result.get('total_pages') or 1)))
                obras=[]
                for x in result.get('results',[]):
                    names={catalogo_grupos.normal(x.get(k) or '') for k in ('title','original_title','name','original_name')}
                    names.discard('')
                    year=(x.get('release_date') or x.get('first_air_date') or '')[:4]
                    if x.get('id') and names and year.isdigit():obras.append((plataforma,tipo,x['id'],json.dumps(sorted(names)),year))
                with closing(db()) as c:
                    c.executemany('INSERT OR REPLACE INTO obras VALUES (?,?,?,?,?)',obras)
                    c.execute('INSERT OR REPLACE INTO progresso VALUES (?,?,?,?,?)',(plataforma,tipo,page,total,time.time()));c.commit()
                log(PLATAFORMAS[plataforma][0], 'séries' if tipo=='tv' else 'filmes',f'página {page}/{total}; títulos nesta página: {len(obras)}')
                if page>=total:break
                page+=1;time.sleep(.4)
        log('Concluído:',PLATAFORMAS[plataforma][0])
    except Exception as exc:
        log('Erro em',PLATAFORMAS[plataforma][0],type(exc).__name__,str(exc)[:150])
        with LOCK:ERROS[plataforma]=str(exc)[:150]
    finally:
        if lock:
            lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1);lock.close()
        with LOCK:RUNNING.discard(plataforma)

def dados(plataforma):
    if not plataforma:return set(),False,''
    iniciar(plataforma)
    with closing(db()) as c: rows=c.execute('SELECT tipo,nomes,ano FROM obras WHERE plataforma=?',(plataforma,)).fetchall()
    obras=set()
    for tipo,raw,ano in rows:
        for nome in json.loads(raw):obras.add((tipo,nome,ano))
    with LOCK: erro=ERROS.get(plataforma,'')
    return obras,em_execucao(plataforma),erro

def corresponde(group, obras):
    for x in group:
        tipo=catalogo_grupos.tipo(x)
        ano=(x.get('data') or '')[:4]
        if not ano.isdigit():
            import re
            m=re.search(r'\((19\d\d|20\d\d)\)',x.get('nome',''))
            ano=m.group(1) if m else ''
        if tipo not in ('tv','movie') or not ano:continue
        nome=catalogo_grupos.normal(catalogo_grupos.nome_base(x.get('nome','')))
        if (tipo,nome,ano) in obras:return True
    return False

if __name__ == '__main__':
    import catalogo_celular
    credencial=DB.parent/'tmdb_credenciais.dat'
    tmdb_dados.KEY=catalogo_celular.dpapi(credencial.read_bytes(),False).decode('utf8')
    log('Atualização de originais iniciada em segundo plano.')
    for plataforma in PLATAFORMAS:coletar(plataforma)
    log('Verificação das plataformas finalizada.')
