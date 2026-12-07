"""Favoritos persistentes compartilhados pelo site e pela Roku."""
import sqlite3,time
from contextlib import closing
from pathlib import Path
DB=Path(__file__).resolve().parent/'favoritos.sqlite3'

def conectar():
    c=sqlite3.connect(DB,timeout=20)
    c.execute('CREATE TABLE IF NOT EXISTS favoritos(pagina TEXT PRIMARY KEY, adicionado REAL NOT NULL)')
    return c

def paginas():
    with closing(conectar()) as c:return {row[0] for row in c.execute('SELECT pagina FROM favoritos')}

def datas():
    with closing(conectar()) as c:
        return dict(c.execute('SELECT pagina,adicionado FROM favoritos'))

def adicionado_em(grupo, guardadas):
    return max((guardadas[x['pagina']] for x in grupo if x.get('pagina') in guardadas), default=None)

def contem(grupo,guardadas):
    return any(x.get('pagina') in guardadas for x in grupo)

def definir(grupo,ativo):
    paginas_grupo={x.get('pagina') for x in grupo if x.get('pagina')}
    if not paginas_grupo:raise ValueError('Título não encontrado no catálogo.')
    with closing(conectar()) as c:
        if ativo:
            agora=time.time()
            c.executemany('INSERT OR IGNORE INTO favoritos VALUES (?,?)',[(p,agora) for p in paginas_grupo])
        else:
            c.executemany('DELETE FROM favoritos WHERE pagina=?',[(p,) for p in paginas_grupo])
        c.commit()
    return ativo
