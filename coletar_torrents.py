#!/usr/bin/env python3
"""Coleta links magnet e arquivos .torrent publicados no Planeta Filmes."""
import importacoes
import argparse
import deduplicar
import html
from html.parser import HTMLParser
import json
import os
import tempfile
import socket
import urllib.error
import re
from pathlib import Path
import sqlite3
import time
from urllib.parse import urljoin, urlparse, urlencode
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET

BASE = 'https://planetafilmes4.com/'
PASTA = Path(__file__).resolve().parent
AGENT = 'ColetorTorrents/1.0'
last_request = 0.0
intervalo_requisicao = 10

def fetch(url, data=None, *, referer=None):
    global last_request
    for tentativa in range(3):
        wait = intervalo_requisicao - (time.monotonic() - last_request)
        if wait > 0: time.sleep(wait)
        headers={'User-Agent': AGENT}
        if referer:
            headers.update({'Referer':referer,'X-Requested-With':'XMLHttpRequest'})
        req = Request(url, data=data, headers=headers)
        last_request = time.monotonic()
        try:
            with urlopen(req, timeout=45) as response: return response.read()
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (429,500,502,503,504): raise
            if tentativa == 2: raise
            delay=10 * (tentativa+1)
            if isinstance(exc,urllib.error.HTTPError):
                retry=exc.headers.get('Retry-After','')
                if retry.isdigit():delay=max(delay,min(int(retry),300))
            print(f'Falha temporária; tentando novamente em {delay} segundos: {exc}',flush=True)
            time.sleep(delay)

def torrent(url):
    return url.lower().startswith('magnet:?') or urlparse(url).path.lower().endswith('.torrent')

class Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.post = None; self.buttons = []; self.links = set(); self.titulo = ''; self.imagem = ''; self.in_title = False; self.in_image = False; self.capture = None; self.variant = {}
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = a.get('class', '').split()
        if tag == 'h1' and 'single-title' in classes: self.in_title = True
        if tag == 'div' and 'single-image-section' in classes: self.in_image = True
        if tag == 'img' and self.in_image and not self.imagem:
            self.imagem = urljoin(BASE, a.get('src', '')); self.in_image = False
        if tag == 'div' and 'lumen-item' in classes and 'odl-item' in classes: self.variant = {}
        if tag == 'span':
            for cls, key in [('lumen-bloco-q','qualidade'), ('lumen-item-fmt','formato'), ('lumen-stat-size','tamanho')]:
                if cls in classes: self.capture = key; self.variant[key] = ''
        if a.get('data-dl-post'): self.post = a['data-dl-post']
        if tag == 'button' and a.get('data-dl-kind') == 'download' and a.get('data-dl-magnet') == '1':
            if self.post and all(a.get('data-dl-' + k) is not None for k in ('group','index')):
                self.buttons.append((self.post, a['data-dl-group'], a['data-dl-index'], self.variant.get('qualidade','').strip(), self.variant.get('formato','').strip(), self.variant.get('tamanho','').strip()))
        if tag == 'a' and a.get('href'):
            link = urljoin(BASE, html.unescape(a['href']))
            if torrent(link): self.links.add(link)
    def handle_data(self, data):
        if self.in_title: self.titulo += data
        if self.capture: self.variant[self.capture] += data
    def handle_endtag(self, tag):
        if tag == 'h1': self.in_title = False
        if tag == 'span' and self.capture: self.capture = None

def export(db):
    # Troca atômica evita arquivo parcial durante leitura e gravações simultâneas.
    fd, temp = tempfile.mkstemp(prefix='torrents_',suffix='.tmp',dir=PASTA)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            tem_removidos=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seeds_removidos'").fetchone()
            sql='SELECT DISTINCT l.link FROM links l WHERE NOT EXISTS (SELECT 1 FROM seeds_removidos r WHERE r.pagina=l.pagina AND r.link=l.link) ORDER BY l.link' if tem_removidos else 'SELECT DISTINCT link FROM links ORDER BY link'
            for (link,) in db.execute(sql):
                f.write(link + '\n')
        os.replace(temp,PASTA / 'torrents.txt')
    finally:
        if os.path.exists(temp): os.unlink(temp)

def schema(db):
    db.executescript('CREATE TABLE IF NOT EXISTS paginas (url TEXT PRIMARY KEY, concluida INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS links (pagina TEXT, link TEXT, UNIQUE(pagina,link)); CREATE TABLE IF NOT EXISTS mapas (url TEXT PRIMARY KEY, concluido INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS detalhes (pagina TEXT PRIMARY KEY, titulo TEXT NOT NULL, imagem TEXT NOT NULL); CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT); CREATE TABLE IF NOT EXISTS opcoes (pagina TEXT NOT NULL, grupo TEXT NOT NULL, indice TEXT NOT NULL, link TEXT NOT NULL, qualidade TEXT NOT NULL, formato TEXT NOT NULL, tamanho TEXT NOT NULL, PRIMARY KEY(pagina,grupo,indice));')


def main():
    global intervalo_requisicao
    intervalo_requisicao = 2
    print('Intervalo entre requisições: 2 segundos.', flush=True)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--limite', type=int, default=0, help='Número máximo de páginas nesta execução; 0 = todas')
    args = ap.parse_args()
    db = sqlite3.connect(PASTA / 'progresso_torrents.sqlite3', timeout=60)
    schema(db)
    if not db.execute("SELECT 1 FROM config WHERE chave='metadados_v1'").fetchone():
        db.execute('UPDATE paginas SET concluida=0'); db.execute("INSERT INTO config VALUES ('metadados_v1','1')"); db.commit()
    if not db.execute("SELECT 1 FROM config WHERE chave='variantes_v1'").fetchone():
        db.execute('UPDATE paginas SET concluida=0'); db.execute("INSERT INTO config VALUES ('variantes_v1','1')"); db.commit()
    db.execute('CREATE TABLE IF NOT EXISTS planeta_tentativas(url TEXT PRIMARY KEY, tentativas INTEGER NOT NULL, proxima REAL NOT NULL, erro TEXT NOT NULL)')
    deduplicar.preparar(db); db.commit()
    importacoes.aguardar("planeta")
    robots_text = fetch(urljoin(BASE, 'robots.txt')).decode('utf-8', 'replace')
    robots = RobotFileParser(); robots.parse(robots_text.splitlines())
    def allowed(url): return robots.can_fetch(AGENT, url)
    def get(url, data=None):
        if not allowed(url): raise RuntimeError('Bloqueado pelo robots.txt: ' + url)
        return fetch(url, data)
    db.execute('INSERT OR IGNORE INTO mapas(url) VALUES (?)', (urljoin(BASE, 'sitemap_index.xml'),)); db.commit()
    while row := db.execute('SELECT url FROM mapas WHERE concluido=0 LIMIT 1').fetchone():
        importacoes.aguardar('planeta')
        url = row[0]; print('Mapa:', url, flush=True)
        root = ET.fromstring(get(url))
        kind = root.tag.rsplit('}', 1)[-1]
        for node in root:
            loc = next((x.text for x in node if x.tag.rsplit('}',1)[-1] == 'loc'), None)
            if not loc or urlparse(loc).netloc != urlparse(BASE).netloc: continue
            if kind == 'sitemapindex': db.execute('INSERT OR IGNORE INTO mapas(url) VALUES (?)', (loc,))
            elif kind == 'urlset': db.execute('INSERT OR IGNORE INTO paginas(url) VALUES (?)', (loc,))
        db.execute('UPDATE mapas SET concluido=1 WHERE url=?', (url,)); db.commit()
    count = 0
    while not args.limite or count < args.limite:
        importacoes.aguardar("planeta")
        row = db.execute('SELECT p.url FROM paginas p LEFT JOIN planeta_tentativas t ON p.url=t.url WHERE p.concluida=0 AND (t.proxima IS NULL OR t.proxima<=?) ORDER BY p.rowid LIMIT 1',(time.time(),)).fetchone()
        if not row:
            pendentes=db.execute('SELECT count(*) FROM paginas WHERE concluida=0').fetchone()[0]
            if not pendentes: break
            proxima=db.execute('SELECT min(t.proxima) FROM planeta_tentativas t JOIN paginas p ON p.url=t.url WHERE p.concluida=0').fetchone()[0]
            espera=max(1,min(60,(proxima-time.time()) if proxima else 60))
            print(f'{pendentes} página(s) pendente(s); aguardando {int(espera)} segundos para nova tentativa.',flush=True)
            time.sleep(espera); continue
        url = row[0]
        if db.execute('SELECT 1 FROM links WHERE pagina=? LIMIT 1',(url,)).fetchone():
            db.execute('UPDATE paginas SET concluida=1 WHERE url=?',(url,))
            db.execute('DELETE FROM planeta_tentativas WHERE url=?',(url,)); db.commit()
            print('Página já tem torrent indexado; ignorada:',url,flush=True)
            continue
        print('Página:', url, flush=True)
        try:
            parser = Links(); parser.feed(get(url).decode('utf-8', 'replace'))
            opcoes = []
            for post, group, index, qualidade, formato, tamanho in set(parser.buttons):
                payload = urlencode({'action':'lumen_dl_reveal','post_id':post,'group':group,'kind':'download','index':index}).encode()
                result = json.loads(get(urljoin(BASE, 'wp-admin/admin-ajax.php'), payload))
                link = result.get('data', {}).get('url', '') if result.get('success') else ''
                if torrent(link):
                    parser.links.add(link)
                    opcoes.append((url, group, index, link, qualidade, formato, tamanho))
                elif not link: raise RuntimeError('O site não retornou o link solicitado')
            encontrados = len(parser.links)
            db.execute('BEGIN IMMEDIATE')
            parser.links = deduplicar.planeta(db, url, parser.links)
            opcoes = [opcao for opcao in opcoes if opcao[3] in parser.links]
            db.execute('DELETE FROM opcoes WHERE pagina=?', (url,))
            db.executemany('INSERT INTO opcoes VALUES (?,?,?,?,?,?,?)', opcoes)
            db.execute('DELETE FROM links WHERE pagina=?', (url,))
            for link in parser.links: db.execute('INSERT OR IGNORE INTO links VALUES (?,?)', (url, link))
            titulo = re.sub(r'\s+Torrent(?=\s|$)', '', parser.titulo.strip(), flags=re.I)
            db.execute('INSERT OR REPLACE INTO detalhes VALUES (?,?,?)', (url, titulo, parser.imagem))
            db.execute('UPDATE paginas SET concluida=1 WHERE url=?', (url,)); db.execute('DELETE FROM planeta_tentativas WHERE url=?',(url,)); db.commit()
            if (count + 1) % 25 == 0: export(db)
            print(f'Links na página: {encontrados}; indexados: {len(parser.links)}; duplicados ignorados: {encontrados-len(parser.links)}.',flush=True)
            if encontrados == 0: print('Nenhum link torrent visível na página.',flush=True)
        except Exception as exc:
            db.rollback()
            previous=db.execute('SELECT tentativas FROM planeta_tentativas WHERE url=?',(url,)).fetchone()
            tentativas=(previous[0] if previous else 0)+1
            espera=min(3600,60*(2**min(tentativas-1,6)))
            db.execute('INSERT OR REPLACE INTO planeta_tentativas VALUES (?,?,?,?)',(url,tentativas,time.time()+espera,str(exc)[:500]));db.commit()
            print(f'Erro nesta página; nova tentativa em {espera}s. Continuando: {exc}',flush=True)
            continue
        count += 1
    export(db)
    print('Links salvos em torrents.txt. Páginas pendentes:', db.execute('SELECT count(*) FROM paginas WHERE concluida=0').fetchone()[0])

if __name__ == '__main__':
    try:
        with importacoes.exclusivo('planeta') as livre:
            if livre: main()
    except KeyboardInterrupt: print('\nInterrompido. Execute novamente para continuar.')
