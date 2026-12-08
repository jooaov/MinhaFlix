"""Importação retomável e busca de novidades do ApacheTorrents."""
import argparse
import re
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import closing
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

import coletar_torrents as shared
import deduplicar
import importacoes

BASE = 'https://apachetorrents.com/'
DB = shared.PASTA / 'progresso_torrents.sqlite3'
LOG = shared.PASTA / 'atualizacoes_apachetorrents.log'
FONTE = 'apache'
REDE = threading.Lock()
ULTIMA = 0.0
INTERVALO = 2.0


def fetch(url):
    global ULTIMA
    with REDE:
        time.sleep(max(0, ULTIMA + INTERVALO - time.monotonic()))
        ULTIMA = time.monotonic()
        with urlopen(Request(url, headers={'User-Agent': shared.AGENT}), timeout=30) as r:
            return r.read()


def robot():
    global INTERVALO
    r = RobotFileParser()
    r.parse(fetch(urljoin(BASE, 'robots.txt')).decode('utf8', 'replace').splitlines())
    INTERVALO = max(2, r.crawl_delay(shared.AGENT) or r.crawl_delay('*') or 0)
    return r


def obter(url, robots):
    if not robots.can_fetch(shared.AGENT, url):
        raise ValueError('Bloqueado pelo robots.txt: ' + url)
    return fetch(url)


def pagina_obra(url):
    p = urlsplit(urljoin(BASE, url))
    if p.scheme == 'https' and p.netloc == 'apachetorrents.com' and re.fullmatch(r'/[^/]+-baixar-torrent/?', p.path):
        return urljoin(BASE, p.path.rstrip('/') + '/')


class Recentes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = {}

    def handle_starttag(self, tag, attrs):
        if tag == 'a' and (url := pagina_obra(dict(attrs).get('href', ''))):
            self.urls[url] = None


class Post(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ''
        self.image = ''
        self.h1 = False
        self.variants = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'h1' and 'item-h1' in a.get('class', '').split():
            self.h1 = True
        if tag == 'meta' and a.get('property') == 'og:image':
            self.image = a.get('content', '')
        if tag != 'a':
            return
        link = urljoin(BASE, a.get('href', '').strip())
        if not shared.torrent(link):
            return
        dn = parse_qs(urlsplit(link).query).get('dn', [''])[0]
        label = a.get('title', '').split(' — ', 1)[-1] or dn
        texto = label + ' ' + self.title + ' ' + dn
        idioma = next((nome for regex, nome in (
            (r'dual[ ._-]*(?:[áa]udio)?', 'dual_audio'),
            (r'legendad', 'legendado'), (r'dublad', 'dublado'), (r'nacional', 'nacional'),
        ) if re.search(regex, texto, re.I)), 'sem_idioma')
        qualidade = re.search(r'\b(?:2160|1080|720|480)p\b|\b4k\b', label + ' ' + dn, re.I)
        tamanho = re.search(r'\b\d+[.,]?\d*\s*(?:GB|MB|TB)\b', label, re.I)
        self.variants.append((link, idioma, qualidade[0] if qualidade else '', tamanho[0] if tamanho else '', label))

    def handle_data(self, data):
        if self.h1:
            self.title += data

    def handle_endtag(self, tag):
        if tag == 'h1' and self.h1:
            self.h1 = False
            full = ' '.join(self.title.split())
            titulo = re.split(r'\s+Torrent\b', full, maxsplit=1, flags=re.I)[0]
            ano = re.search(r'\((?:19|20)\d{2}\)', full)
            self.title = titulo + (' ' + ano[0] if ano and ano[0] not in titulo else '')


def abrir_banco():
    db = sqlite3.connect(DB, timeout=30)
    shared.schema(db)
    db.executescript('''
        CREATE TABLE IF NOT EXISTS apache_mapas(url TEXT PRIMARY KEY, concluido INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS apache_fila(
            url TEXT PRIMARY KEY, origem TEXT NOT NULL, estado TEXT NOT NULL DEFAULT 'pendente',
            tentativas INTEGER NOT NULL DEFAULT 0, proxima REAL NOT NULL DEFAULT 0, erro TEXT NOT NULL DEFAULT '');
        CREATE INDEX IF NOT EXISTS apache_fila_pendente ON apache_fila(estado,origem,proxima);
    ''')
    with db:
        deduplicar.preparar(db)
    return db


def pronto(db):
    try:
        return (bool(db.execute('SELECT 1 FROM apache_mapas LIMIT 1').fetchone())
                and not db.execute('SELECT 1 FROM apache_mapas WHERE concluido=0 LIMIT 1').fetchone()
                and bool(db.execute("SELECT 1 FROM apache_fila WHERE origem='inicial' LIMIT 1").fetchone())
                and not db.execute("SELECT 1 FROM apache_fila WHERE origem='inicial' AND estado='pendente' LIMIT 1").fetchone())
    except sqlite3.OperationalError:
        return False


def progresso(db):
    try:
        totals = dict(db.execute("SELECT estado,count(*) FROM apache_fila WHERE origem='inicial' GROUP BY estado"))
        faltam_mapas = db.execute('SELECT 1 FROM apache_mapas WHERE concluido=0 LIMIT 1').fetchone()
    except sqlite3.OperationalError:
        return 'Preparando a fila de importação inicial.'
    if not totals or faltam_mapas:
        return 'Descobrindo páginas pelos mapas do site.'
    return (f"Páginas: {totals.get('concluida',0)}/{sum(totals.values())} | "
            f"Pend.: {totals.get('pendente',0)} | Erros: {totals.get('erro',0)}")


def enfileirar(db, urls, origem):
    with db:
        db.executemany('INSERT OR IGNORE INTO apache_fila(url,origem) VALUES (?,?)', ((u, origem) for u in urls))


def mapas(db, robots):
    with db:
        db.execute('INSERT OR IGNORE INTO apache_mapas(url) VALUES (?)', (urljoin(BASE, 'sitemap.xml'),))
    while row := db.execute('SELECT url FROM apache_mapas WHERE concluido=0 LIMIT 1').fetchone():
        importacoes.aguardar(FONTE)
        url = row[0]
        root = ET.fromstring(obter(url, robots))
        locs = [node.text for node in root.iter() if node.tag.rsplit('}', 1)[-1] == 'loc' and node.text]
        if not locs:
            raise ValueError('Mapa retornou sem endereços: ' + url)
        with db:
            if root.tag.endswith('sitemapindex'):
                validos = [u for u in locs if re.fullmatch(r'https://apachetorrents\.com/post-sitemap\d*\.xml', u)]
                if not validos:
                    raise ValueError('Nenhum mapa de títulos encontrado.')
                db.executemany('INSERT OR IGNORE INTO apache_mapas(url) VALUES (?)', ((u,) for u in validos))
            elif root.tag.endswith('urlset'):
                db.executemany("INSERT OR IGNORE INTO apache_fila(url,origem) VALUES (?,'inicial')",
                               ((post,) for raw in locs if (post := pagina_obra(raw))))
            else:
                raise ValueError('Formato de mapa desconhecido.')
            db.execute('UPDATE apache_mapas SET concluido=1 WHERE url=?', (url,))
        print('Mapa:', url, flush=True)


def recentes(db, robots, inicial=False):
    for numero in range(1, 51):
        if importacoes.pausada(FONTE):
            return
        url = BASE if numero == 1 else urljoin(BASE, f'pagina/{numero}/')
        try:
            p = Recentes()
            p.feed(obter(url, robots).decode('utf8', 'replace'))
        except HTTPError as exc:
            if numero > 1 and exc.code == 404:
                return
            raise
        if not p.urls:
            if numero == 1:
                raise ValueError('Lista de títulos da página inicial não encontrada.')
            return
        conhecidos = any(db.execute("SELECT 1 FROM apache_fila WHERE url=? AND estado!='pendente'", (u,)).fetchone()
                         for u in p.urls)
        enfileirar(db, p.urls, 'inicial' if inicial else 'novidades')
        if inicial or conhecidos:
            return


def indexar(db, url, robots):
    p = Post()
    p.feed(obter(url, robots).decode('utf8', 'replace'))
    if not p.title:
        raise ValueError('Título não encontrado.')
    candidatos = list(dict.fromkeys(v[0] for v in p.variants))
    db.execute('BEGIN IMMEDIATE')
    with db:
        novos = set(deduplicar.filtrar(db, url, candidatos, FONTE))
        db.execute('INSERT OR IGNORE INTO paginas VALUES (?,1)', (url,))
        db.execute('INSERT OR REPLACE INTO detalhes VALUES (?,?,?)', (url,p.title,p.image))
        for i, (link, idioma, qualidade, tamanho, label) in enumerate(p.variants):
            if link not in novos:
                continue
            db.execute('INSERT OR IGNORE INTO links VALUES (?,?)', (url,link))
            db.execute('INSERT OR IGNORE INTO opcoes VALUES (?,?,?,?,?,?,?)',
                       (url,idioma,str(i),link,qualidade,label,tamanho))
            novos.remove(link)
        db.execute("UPDATE apache_fila SET estado='concluida',erro='' WHERE url=?", (url,))
    return p.title, len(candidatos), db.execute('SELECT count(*) FROM links WHERE pagina=?',(url,)).fetchone()[0]


def registrar(log, mensagem):
    linha = time.strftime('%Y-%m-%d %H:%M:%S ') + mensagem
    if log:
        with log.open('a', encoding='utf8') as f:
            f.write(linha + '\n')
    else:
        print(linha, flush=True)


def processar(db, robots, origem, limite=0):
    log = LOG if origem == 'novidades' else None
    total = feitas = 0
    while not limite or feitas < limite:
        if log:
            if importacoes.pausada(FONTE):
                break
        else:
            importacoes.aguardar(FONTE)
        row = db.execute("SELECT url,tentativas FROM apache_fila WHERE estado='pendente' AND origem=? AND proxima<=? ORDER BY rowid LIMIT 1",
                         (origem,time.time())).fetchone()
        if not row:
            break
        url, tentativas = row
        try:
            titulo, links, adicionados = indexar(db, url, robots)
            registrar(log, f'Página: {url}\n{titulo} | Torrents encontrados: {links} | Adicionados: {adicionados} | Duplicados: {links-adicionados}')
            total += bool(adicionados)
        except (OSError, ValueError) as exc:
            permanente = isinstance(exc, HTTPError) and exc.code in (404,410)
            atraso = min(3600,60 * 2**tentativas)
            retry = exc.headers.get('Retry-After','') if isinstance(exc, HTTPError) else ''
            if retry.isdigit():
                atraso = max(atraso,int(retry))
            with db:
                db.execute('UPDATE apache_fila SET estado=?,tentativas=?,proxima=?,erro=? WHERE url=?',
                           ('erro' if permanente or tentativas>=4 else 'pendente',tentativas+1,time.time()+atraso,str(exc)[:300],url))
            registrar(log, f'Falha em {url} | {exc}')
            if isinstance(exc, HTTPError) and exc.code in (403,429):
                if not permanente:
                    time.sleep(atraso if not log else 0)
                break
        feitas += 1
        if not log and feitas % 100 == 0:
            shared.export(db)
    if total:
        shared.export(db)
    return total


def novidades():
    if importacoes.pausada(FONTE):
        return False
    with importacoes.exclusivo(FONTE) as livre:
        if not livre:
            return False
        with closing(abrir_banco()) as db:
            if not pronto(db):
                return False
            robots = robot()
            recentes(db, robots)
            novos = processar(db, robots, 'novidades')
            registrar(LOG, f'{novos} título(s) com novas fontes.')
            return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limite', type=int, default=0)
    parser.add_argument('--novidades', action='store_true')
    args = parser.parse_args()
    if args.novidades:
        novidades()
        return
    with importacoes.exclusivo(FONTE) as livre:
        if not livre:
            return
        while True:
            importacoes.aguardar(FONTE)
            try:
                with closing(abrir_banco()) as db:
                    if pronto(db):
                        return
                    robots = robot()
                    if not db.execute("SELECT 1 FROM apache_fila LIMIT 1").fetchone():
                        recentes(db, robots, inicial=True)
                    mapas(db, robots)
                    processar(db, robots, 'inicial', args.limite)
                    if pronto(db) or args.limite:
                        pendentes, erros = db.execute("SELECT count(*) FILTER(WHERE estado='pendente'),count(*) FILTER(WHERE estado='erro') FROM apache_fila WHERE origem='inicial'").fetchone()
                        registrar(None, f'Importação inicial: {pendentes} pendente(s), {erros} erro(s).')
                        return
            except (OSError, ValueError, sqlite3.Error, ET.ParseError) as exc:
                registrar(None, f'Falha temporária: {exc}')
            time.sleep(60)


if __name__ == '__main__':
    main()
