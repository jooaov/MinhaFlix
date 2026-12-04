"""Importação retomável do catálogo público do RedeCanais.

O banco produzido é independente: inclusão na Draquinaflix e reprodução
dependem de integração adicional. Não executa download de vídeos.
"""
import argparse
import html
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'redecanais_catalogo.sqlite3'
BASE = 'https://www18.redecanais.in/'
INTERVALO = 2.0
ULTIMA = 0.0


def db():
    con = sqlite3.connect(DB, timeout=30)
    con.executescript('''
    CREATE TABLE IF NOT EXISTS fila(url TEXT PRIMARY KEY, tipo TEXT NOT NULL,
      estado TEXT NOT NULL DEFAULT 'pendente', tentativas INTEGER NOT NULL DEFAULT 0,
      proxima REAL NOT NULL DEFAULT 0, erro TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS titulos(url TEXT PRIMARY KEY, nome TEXT NOT NULL,
      imagem TEXT NOT NULL, tipo TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS episodios(url TEXT PRIMARY KEY, serie TEXT NOT NULL,
      temporada INTEGER NOT NULL, numero INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS fontes(url TEXT NOT NULL, post TEXT NOT NULL,
      tipo TEXT NOT NULL, numero TEXT NOT NULL, nome TEXT NOT NULL,
      PRIMARY KEY(url, numero));
    CREATE TABLE IF NOT EXISTS config(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS episodios_serie ON episodios(serie, temporada, numero);
    ''')
    return con


def fetch(url):
    global ULTIMA
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or u.hostname != 'www18.redecanais.in':
        raise ValueError('Endereço fora do RedeCanais')
    delay = INTERVALO - (time.monotonic() - ULTIMA)
    if delay > 0:
        time.sleep(delay)
    ULTIMA = time.monotonic()
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Draquinaflix)'})
    with urllib.request.urlopen(req, timeout=35) as response:
        data = response.read(12_000_001)
        if len(data) > 12_000_000:
            raise ValueError('Resposta excede o limite')
        return data


class Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ''
        self.image = ''
        self.links = []
        self.sources = []
        self.heading = False
        self.source = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'h1' and not self.title:
            self.heading = True
        if tag == 'meta' and a.get('property') == 'og:image':
            self.image = a.get('content', '')
        if tag == 'a' and a.get('href'):
            self.links.append(urllib.parse.urljoin(BASE, a['href']))
        if tag == 'li' and 'dooplay_player_option' in a.get('class', '').split():
            if all(a.get(k) for k in ('data-post', 'data-type', 'data-nume')):
                self.source = [a['data-post'], a['data-type'], a['data-nume'], '']

    def handle_data(self, text):
        if self.heading:
            self.title += text
        if self.source is not None:
            self.source[3] += text

    def handle_endtag(self, tag):
        if tag == 'h1':
            self.heading = False
        if tag == 'li' and self.source is not None:
            self.sources.append(self.source)
            self.source = None


def adicionar_mapa():
    root = ET.fromstring(fetch(BASE + 'sitemapindex.xml'))
    maps = [e.text for e in root.iter() if e.tag.endswith('loc') and e.text
            and re.search(r'/post_(movies|tvshows)_part\d+\.xml$', e.text)]
    if not maps:
        raise ValueError('Mapas de filmes e séries não encontrados')
    for url in maps:
        print('Mapa:', url, flush=True)
        doc = ET.fromstring(fetch(url))
        tipo = 'movie' if 'post_movies_' in url else 'tv'
        prefix = '/filme/' if tipo == 'movie' else '/serie/'
        rows = []
        for node in doc.iter():
            if node.tag.endswith('loc') and node.text:
                u = urllib.parse.urlsplit(node.text)
                if u.hostname == 'www18.redecanais.in' and u.path.startswith(prefix):
                    rows.append((node.text, tipo))
        with db() as con:
            con.executemany('INSERT OR IGNORE INTO fila(url,tipo) VALUES (?,?)', rows)
    with db() as con:
        con.execute("INSERT OR REPLACE INTO config VALUES ('mapas','1')")


def indexar(url, tipo):
    page = Parser()
    page.feed(fetch(url).decode('utf-8', 'replace'))
    name = ' '.join(page.title.split())
    if not name:
        raise ValueError('Título não encontrado')
    eps = []
    if tipo == 'tv':
        for link in dict.fromkeys(page.links):
            u = urllib.parse.urlsplit(link)
            m = re.search(r'-(\d+)x(\d+)(?:-|/|$)', u.path)
            if u.hostname == 'www18.redecanais.in' and u.path.startswith('/episodio/') and m:
                eps.append((link, url, int(m.group(1)), int(m.group(2))))
    if tipo == 'tv' and not eps:
        raise ValueError('Nenhum episódio identificado')
    if tipo in ('movie', 'episode') and not page.sources:
        raise ValueError('Nenhuma fonte identificada')
    with db() as con:
        if tipo != 'episode':
            con.execute('INSERT OR REPLACE INTO titulos VALUES (?,?,?,?)', (url, name, page.image, tipo))
        con.executemany('INSERT OR IGNORE INTO episodios VALUES (?,?,?,?)', eps)
        con.executemany("INSERT OR IGNORE INTO fila(url,tipo) VALUES (?,'episode')", [(e[0],) for e in eps])
        con.execute('DELETE FROM fontes WHERE url=?', (url,))
        con.executemany('INSERT INTO fontes VALUES (?,?,?,?,?)',
                        [(url, p, t, n, ' '.join(label.split())) for p, t, n, label in page.sources])
        con.execute("UPDATE fila SET estado='concluida',erro='',proxima=0 WHERE url=?", (url,))
    print('Página:', url, flush=True)
    print(f'Episódios encontrados: {len(eps)} | Fontes encontradas: {len(page.sources)}', flush=True)


def importar():
    while True:
        with db() as con:
            row = con.execute("SELECT url,tipo,tentativas FROM fila WHERE estado='pendente' AND proxima<=? ORDER BY rowid LIMIT 1", (time.time(),)).fetchone()
            remaining = con.execute("SELECT count(*) FROM fila WHERE estado='pendente'").fetchone()[0]
        if not remaining:
            print('Importação concluída.', flush=True)
            return
        if not row:
            print(f'{remaining} página(s) aguardando nova tentativa.', flush=True)
            time.sleep(60)
            continue
        url, tipo, tries = row
        try:
            indexar(url, tipo)
        except Exception as exc:
            delay = min(3600, 60 * 2 ** min(tries, 6))
            with db() as con:
                con.execute('UPDATE fila SET tentativas=?,proxima=?,erro=? WHERE url=?',
                            (tries + 1, time.time() + delay, str(exc)[:300], url))
            print(f'Falha; tentativa em {delay}s: {url} {str(exc)[:200]}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mapa', action='store_true', help='Atualizar a fila a partir dos mapas')
    parser.add_argument('--url', help='Indexar uma página individual')
    parser.add_argument('--tipo', choices=['movie', 'tv', 'episode'])
    args = parser.parse_args()
    if args.url:
        if not args.tipo:
            parser.error('--url exige --tipo')
        indexar(args.url, args.tipo)
        return
    with db() as con:
        mapas = con.execute("SELECT 1 FROM config WHERE chave='mapas'").fetchone()
    if args.mapa or not mapas:
        adicionar_mapa()
    importar()


if __name__ == '__main__':
    main()
