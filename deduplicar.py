"""Evita indexar o mesmo infohash mais de uma vez."""
import base64,re
from urllib.parse import parse_qs,urlsplit

def identificador(link):
    if not link.lower().startswith('magnet:?'):return None
    for xt in parse_qs(urlsplit(link).query).get('xt',[]):
        nested=re.fullmatch(r'(?i)u?magnet:\?xt=(urn:?btih:?(?:[0-9a-f]{40}|[a-z2-7]{32}))',xt)
        if nested:xt=nested.group(1)
        match=re.fullmatch(r'(?i)urn:?btih:?([0-9a-f]{40}|[a-z2-7]{32})',xt)
        if match:
            h=match.group(1).lower()
            if re.fullmatch('[0-9a-f]{40}',h):return h
            if re.fullmatch('[a-z2-7]{32}',h):
                try:return base64.b32decode(h.upper()).hex()
                except ValueError:return None
    return None

def preparar(db):
    db.execute('CREATE TABLE IF NOT EXISTS magnet_indice (hash TEXT NOT NULL, pagina TEXT NOT NULL, link TEXT NOT NULL, fonte TEXT NOT NULL, PRIMARY KEY(pagina,link))')
    db.execute('CREATE INDEX IF NOT EXISTS magnet_indice_hash ON magnet_indice(hash,fonte)')
    db.execute('CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT)')
    if db.execute("SELECT 1 FROM config WHERE chave='deduplicacao_v2'").fetchone():return
    db.execute('DELETE FROM magnet_indice')
    rows=db.execute("SELECT pagina,link FROM links ORDER BY CASE WHEN pagina LIKE '%planetafilmes4.com/%' THEN 0 ELSE 1 END, rowid").fetchall()
    seen=set()
    for page,link in rows:
        h=identificador(link)
        if not h:continue
        if h in seen:
            db.execute('DELETE FROM links WHERE pagina=? AND link=?',(page,link))
            db.execute('DELETE FROM opcoes WHERE pagina=? AND link=?',(page,link))
        else:
            seen.add(h);source='baixe' if '://www.baixetorrent.org/' in page else 'planeta'
            db.execute('INSERT OR IGNORE INTO magnet_indice VALUES (?,?,?,?)',(h,page,link,source))
    # Opções repetidas com o mesmo link em uma página geram somente uma escolha.
    db.execute('DELETE FROM opcoes WHERE rowid NOT IN (SELECT MIN(rowid) FROM opcoes GROUP BY pagina,link)')
    db.execute("INSERT INTO config VALUES ('deduplicacao_v2','1')")

def filtrar(db,page,links,fonte):
    # Preserve os registros próprios até filtrar, pois versões podem ter sido atualizadas.
    db.execute('DELETE FROM magnet_indice WHERE pagina=?',(page,))
    aceitos=[];seen=set()
    for link in links:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seeds_removidos'").fetchone() and db.execute('SELECT 1 FROM seeds_removidos WHERE pagina=? AND link=?',(page,link)).fetchone():continue
        h=identificador(link)
        if h and (h in seen or db.execute('SELECT 1 FROM magnet_indice WHERE hash=? LIMIT 1',(h,)).fetchone()):continue
        aceitos.append(link)
        if h:
            seen.add(h);db.execute('INSERT OR IGNORE INTO magnet_indice VALUES (?,?,?,?)',(h,page,link,fonte))
    return aceitos

def planeta(db,page,links):return set(filtrar(db,page,sorted(links),'planeta'))
def baixe(db,page,variantes):
    validos=set(filtrar(db,page,[v[0] for v in variantes],'baixe'))
    seen=set();resultado=[]
    for v in variantes:
        if v[0] in validos and v[0] not in seen:resultado.append(v);seen.add(v[0])
    return resultado
