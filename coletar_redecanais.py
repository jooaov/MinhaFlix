"""Catalogo de metadados retomavel. Nao resolve players nem baixa videos."""
from __future__ import annotations

import argparse
import contextlib
import email.utils
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse as up
import urllib.request as ur
import urllib.robotparser
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import abyss_duplicatas

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'redecanais_catalogo.sqlite3'
LOG = ROOT / 'importacao_redecanais.log'
LOCKFILE = ROOT / 'redecanais_importacao.lock'
BASE = os.environ.get('REDECANAIS_BASE', 'https://www18.redecanais.in/').rstrip('/') + '/'
AGENT = 'DraquinhaflixCatalog/2.0'
INTERVALO = 2.0
MAX_TENTATIVAS = 5
MAPA_TTL = 24 * 3600
SERIE_TTL = 7 * 86400
TIPOS = {'movie': 'filme', 'tv': 'serie', 'episode': 'episodio'}
ULTIMA = 0.0
_INTERVALO = INTERVALO
_ROBOTS = None
_NET_LOCK = threading.Lock()
_STATE_LOCK = threading.Lock()
_ATIVO = False
_ERRO = ''
_MAPA_RX = re.compile(r'/post_(movies|tvshows)_part\d+\.xml$')
_EP_RX = re.compile(r'^(.*)-(\d+)x(\d+)(?:-[^/]*)?$', re.I)


class AcessoSuspenso(RuntimeError):
    pass


class Conexao(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def db():
    c = sqlite3.connect(DB, timeout=30, factory=Conexao)
    try:
        c.execute('PRAGMA busy_timeout=30000')
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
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
        CREATE TABLE IF NOT EXISTS rc_video_verificado(
          url TEXT PRIMARY KEY, post TEXT NOT NULL, ok INTEGER NOT NULL,
          atualizado REAL NOT NULL, erro TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS rc_fila_abyss(
          url TEXT NOT NULL, post TEXT NOT NULL, proxima REAL NOT NULL DEFAULT 0,
          PRIMARY KEY(url,post));
        CREATE TABLE IF NOT EXISTS rc_video_segunda_tentativa(
          url TEXT NOT NULL, post TEXT NOT NULL, PRIMARY KEY(url, post));
        CREATE TABLE IF NOT EXISTS config(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS rc_mapas(url TEXT PRIMARY KEY, tipo TEXT NOT NULL,
          lastmod TEXT NOT NULL DEFAULT '', estado TEXT NOT NULL DEFAULT 'pendente',
          tentativas INTEGER NOT NULL DEFAULT 0, proxima REAL NOT NULL DEFAULT 0,
          erro TEXT NOT NULL DEFAULT '', atualizado REAL NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS rc_meta(url TEXT PRIMARY KEY,
          lastmod TEXT NOT NULL DEFAULT '', atualizado REAL NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS episodios_serie ON episodios(serie, temporada, numero);
        CREATE INDEX IF NOT EXISTS rc_fila_estado ON fila(estado, proxima);
        CREATE INDEX IF NOT EXISTS rc_fila_ordem ON fila(estado);
        CREATE INDEX IF NOT EXISTS rc_fila_tipo ON fila(tipo, estado);
        ''')
        return c
    except BaseException:
        c.close()
        raise


def log(msg, resultado=None):
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + str(msg)
    if resultado is not None:
        line += '\n' + resultado + '\n'
    print(line, flush=True)
    try:
        with LOG.open('a', encoding='utf-8') as out:
            out.write(line + '\n')
    except OSError:
        pass


def config(c, key):
    row = c.execute('SELECT valor FROM config WHERE chave=?', (key,)).fetchone()
    return row[0] if row else ''


def setconfig(c, key, value):
    c.execute('INSERT OR REPLACE INTO config(chave,valor) VALUES (?,?)', (key, str(value)))


def importacao_pausada(c):
    return config(c, 'rc_importacao_pausada') == '1'


def definir_pausa(pausada):
    if not isinstance(pausada, bool):
        raise ValueError('Informe se a importação deve ficar pausada.')
    with db() as c:
        setconfig(c, 'rc_importacao_pausada', int(pausada))
    log('Pausa da importação solicitada.' if pausada else 'Retomada da importação solicitada.')


def estado_local(ativo=None, erro=None):
    global _ATIVO, _ERRO
    with _STATE_LOCK:
        if ativo is not None:
            _ATIVO = ativo
        if erro is not None:
            _ERRO = str(erro)[:240]


def origem(url):
    u = up.urlsplit(url)
    return (u.scheme.lower(), (u.hostname or '').lower(), u.port or 443)


def normalizar(url, pagina=None):
    try:
        u = up.urlsplit(up.urljoin(pagina or BASE, url.strip()))
        if u.scheme != 'https' or u.username or u.password or origem(u.geturl()) != origem(BASE):
            return None
        path = up.quote(u.path or '/', safe="/%:@!$&'()*+,;=-._~")
        if any(part in ('.', '..') for part in path.split('/')):
            return None
        if tipo_url(path):
            path = path.rstrip('/') + '/'
        return up.urlunsplit((u.scheme, u.netloc.lower(), path, '', ''))
    except (AttributeError, ValueError):
        return None


def tipo_url(url):
    path = up.urlsplit(url).path
    for tipo, prefixo in TIPOS.items():
        if re.fullmatch('/' + prefixo + r'/[^/]+/?', path):
            return tipo
    return None


def slug(url):
    return up.unquote(up.urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1]).casefold()


def existente(c, url):
    # Reutiliza chaves do banco antigo com ou sem barra final.
    if not tipo_url(url):
        return url
    alternativo = url.rstrip('/') if url.endswith('/') else url + '/'
    for tabela in ('fila', 'titulos', 'episodios'):
        row = c.execute(f'SELECT url FROM {tabela} WHERE url IN (?,?) ORDER BY url=? DESC LIMIT 1',
                        (url, alternativo, url)).fetchone()
        if row:
            return row[0]
    return url


class RedirectSeguro(ur.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not normalizar(newurl):
            raise AcessoSuspenso('Redirecionamento para origem nao autorizada')
        if _ROBOTS is not None and not _ROBOTS.can_fetch(AGENT, newurl):
            raise AcessoSuspenso('Redirecionamento bloqueado pelo robots.txt')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, verificar_robots=True):
    global ULTIMA
    if not normalizar(url):
        raise ValueError('URL fora da origem configurada')
    if verificar_robots:
        if _ROBOTS is None:
            preparar_robots()
        if not _ROBOTS.can_fetch(AGENT, url):
            raise PermissionError('URL bloqueada pelo robots.txt')
    with _NET_LOCK:
        delay = _INTERVALO - (time.monotonic() - ULTIMA)
        if delay > 0:
            time.sleep(delay)
        ULTIMA = time.monotonic()
        req = ur.Request(url, headers={'User-Agent': AGENT, 'Accept': 'text/html,application/xml,text/xml,*/*;q=0.1'})
        try:
            with ur.build_opener(RedirectSeguro()).open(req, timeout=35) as response:
                data = response.read(12_000_001)
                if len(data) > 12_000_000:
                    raise ValueError('Resposta excede 12 MB')
                return data
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 429):
                retry = exc.headers.get('Retry-After', '') if exc.headers else ''
                try:
                    segundos = int(retry)
                except ValueError:
                    try:
                        segundos = int(email.utils.parsedate_to_datetime(retry).timestamp() - time.time())
                    except (ValueError, TypeError, OverflowError):
                        segundos = 3600
                with db() as c:
                    setconfig(c, 'rc_suspenso_ate', time.time() + max(60, segundos))
                raise AcessoSuspenso(f'HTTP {exc.code}; acesso suspenso, sem contorno') from exc
            raise


def preparar_robots():
    global _ROBOTS, _INTERVALO
    if _ROBOTS is not None:
        return
    r = urllib.robotparser.RobotFileParser()
    r.set_url(up.urljoin(BASE, 'robots.txt'))
    try:
        body = fetch(r.url, verificar_robots=False)
    except urllib.error.HTTPError as exc:
        if exc.code not in (404, 410):
            raise
        body = b''
    r.parse(body.decode('utf-8', 'replace').splitlines())
    rate = r.request_rate(AGENT) or r.request_rate('*')
    _INTERVALO = max(INTERVALO, r.crawl_delay(AGENT) or r.crawl_delay('*') or 0,
                     (rate.seconds / rate.requests) if rate and rate.requests else 0)
    _ROBOTS = r


@contextlib.contextmanager
def lock_importacao():
    f = LOCKFILE.open('a+b')
    acquired = False
    try:
        f.seek(0, 2)
        if f.tell() == 0:
            f.write(b'1')
            f.flush()
        f.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError:
            pass
        yield acquired
    finally:
        if acquired:
            f.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        f.close()


class Parser(HTMLParser):
    def __init__(self, pagina=None):
        super().__init__(convert_charrefs=True)
        self.pagina = pagina or BASE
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
        if tag == 'meta' and (a.get('property') or '').lower() == 'og:image':
            image = up.urljoin(self.pagina, a.get('content') or '')
            if a.get('content') and up.urlsplit(image).scheme in ('http', 'https'):
                self.image = image
        if tag == 'a' and a.get('href'):
            link = normalizar(a['href'], self.pagina)
            if link and tipo_url(link):
                self.links.append(link)
        # Preserva a leitura de identificadores opacos do coletor antigo.
        # Nao solicita endpoints de players, iframes, streams ou arquivos.
        if tag == 'li' and 'dooplay_player_option' in (a.get('class') or '').split():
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


def xml_rows(raw, expected):
    root = ET.fromstring(raw)
    local = lambda t: t.rsplit('}', 1)[-1]
    if local(root.tag) != expected:
        raise ValueError('XML inesperado: ' + local(root.tag))
    tag = 'sitemap' if expected == 'sitemapindex' else 'url'
    for node in root:
        if local(node.tag) != tag:
            continue
        fields = {local(x.tag): (x.text or '').strip() for x in node}
        if fields.get('loc'):
            yield fields['loc'], fields.get('lastmod', '')


def enfileirar(c, url, tipo, lastmod=''):
    url = existente(c, url)
    row = c.execute('SELECT lastmod FROM rc_meta WHERE url=?', (url,)).fetchone()
    added = c.execute('INSERT OR IGNORE INTO fila(url,tipo) VALUES (?,?)', (url, tipo)).rowcount
    if row and lastmod and row[0] and lastmod != row[0]:
        c.execute("UPDATE fila SET estado='pendente',tentativas=0,proxima=0,erro='' WHERE url=? AND estado IN ('concluida','erro')", (url,))
    c.execute('INSERT OR IGNORE INTO rc_meta(url,lastmod) VALUES (?,?)', (url, lastmod))
    if lastmod:
        c.execute('UPDATE rc_meta SET lastmod=? WHERE url=?', (lastmod, url))
    return url, added


def descobrir_mapas(forcar=False):
    rows = {}
    for raw, lastmod in xml_rows(fetch(up.urljoin(BASE, 'sitemapindex.xml')), 'sitemapindex'):
        url = normalizar(raw)
        match = _MAPA_RX.search(up.urlsplit(url).path) if url else None
        if match:
            rows[url] = ('movie' if match.group(1) == 'movies' else 'tv', lastmod)
    if not rows:
        raise ValueError('Mapas de filmes/series nao encontrados no XML')
    now = time.time()
    with db() as c:
        for url, (tipo, lastmod) in rows.items():
            old = c.execute('SELECT lastmod,estado,atualizado FROM rc_mapas WHERE url=?', (url,)).fetchone()
            if old is None:
                c.execute('INSERT INTO rc_mapas(url,tipo,lastmod) VALUES (?,?,?)', (url, tipo, lastmod))
            elif forcar or (lastmod and lastmod != old[0]) or (not lastmod and old[1] == 'concluida' and now-old[2] >= MAPA_TTL):
                c.execute("UPDATE rc_mapas SET estado='pendente',lastmod=?,tentativas=0,proxima=0,erro='' WHERE url=?", (lastmod, url))
        setconfig(c, 'rc_mapas_descobertos', 1)
        setconfig(c, 'rc_ultima_descoberta', now)
    log(f'Sitemaps identificados: {len(rows)}')


def falha(tabela, url, tentativas, exc):
    if isinstance(exc, AcessoSuspenso):
        raise exc
    tentativas += 1
    permanente = isinstance(exc, PermissionError) or (isinstance(exc, urllib.error.HTTPError) and exc.code in (404, 410))
    final = permanente or tentativas >= MAX_TENTATIVAS
    proxima = 0 if final else time.time() + min(3600, 60 * 2 ** (tentativas-1))
    with db() as c:
        c.execute(f'UPDATE {tabela} SET estado=?,tentativas=?,proxima=?,erro=? WHERE url=?',
                  ('erro' if final else 'pendente', tentativas, proxima, str(exc)[:300], url))
    log(f'{"Erro final" if final else "Nova tentativa programada"} ({tentativas}/{MAX_TENTATIVAS}): {url} | {exc}')


def adicionar_mapa(forcar=False, limite=0, stop=None, sem_espera=False, descobrir=False):
    with db() as c:
        if importacao_pausada(c):
            return False
        existe = config(c, 'rc_mapas_descobertos') == '1'
    if forcar or descobrir or not existe:
        descobrir_mapas(forcar)
    feitos = 0
    while not (stop and stop.is_set()) and (not limite or feitos < limite):
        with db() as c:
            if importacao_pausada(c):
                return False
            row = c.execute("SELECT url,tipo,tentativas FROM rc_mapas WHERE estado='pendente' AND proxima<=? ORDER BY rowid LIMIT 1", (time.time(),)).fetchone()
            pendentes = c.execute("SELECT count(*) FROM rc_mapas WHERE estado='pendente'").fetchone()[0]
            if not pendentes:
                ok = c.execute("SELECT count(*) FROM rc_mapas WHERE estado='concluida'").fetchone()[0]
                if ok:
                    setconfig(c, 'mapas', 1)
                return True
        if not row:
            if sem_espera:
                return False
            if stop:
                stop.wait(30)
            else:
                time.sleep(30)
            continue
        url, tipo, tries = row
        feitos += 1
        try:
            rows = {}
            for raw, lastmod in xml_rows(fetch(url), 'urlset'):
                page = normalizar(raw)
                if page and tipo_url(page) == tipo:
                    rows[page] = lastmod
            if not rows:
                raise ValueError('Mapa sem URLs validas do tipo esperado')
            with db() as c:
                novos = sum(enfileirar(c, page, tipo, mod)[1] for page, mod in rows.items())
                c.execute("UPDATE rc_mapas SET estado='concluida',tentativas=0,proxima=0,erro='',atualizado=? WHERE url=?", (time.time(), url))
            log(f'Mapa concluido: {url} | {len(rows)} titulos | {novos} novos')
        except Exception as exc:
            falha('rc_mapas', url, tries, exc)
    with db() as c:
        pendentes = c.execute("SELECT count(*) FROM rc_mapas WHERE estado='pendente'").fetchone()[0]
        if not pendentes and c.execute("SELECT 1 FROM rc_mapas WHERE estado='concluida' LIMIT 1").fetchone():
            setconfig(c, 'mapas', 1)
    return not pendentes


def episodios_da_serie(page, url):
    series_slug = slug(url)
    result = {}
    for link in page.links:
        if tipo_url(link) != 'episode':
            continue
        match = _EP_RX.fullmatch(slug(link))
        if match and match.group(1) == series_slug:
            result[link] = (int(match.group(2)), int(match.group(3)))
    return result


def filmeflix_equivalente(url, tipo):
    nome = slug(url)
    if tipo == 'movie':
        return 'filmes/' + up.quote(nome) + '/'
    if tipo == 'episode' and (ep := _EP_RX.fullmatch(nome)):
        serie, temporada, numero = ep.groups()
        return f'episodios/{up.quote(serie)}-{int(temporada)}x{int(numero)}/'
    return ''


def indexar(url, tipo):
    url = normalizar(url)
    if not url or tipo_url(url) != tipo:
        raise ValueError('URL e tipo incompativeis')
    with db() as c:
        url, _ = enfileirar(c, url, tipo)
    page = Parser(url)
    page.feed(fetch(url).decode('utf-8', 'replace'))
    page.close()
    name = ' '.join(page.title.split())
    if not name:
        raise ValueError('Titulo nao encontrado')
    eps = episodios_da_serie(page, url) if tipo == 'tv' else {}
    if tipo == 'tv' and not eps:
        raise ValueError('Nenhum episodio associado identificado; verificar HTML')
    refs = {n: (url, p, t, n, ' '.join(label.split())) for p, t, n, label in page.sources}
    duplicada = False
    if '4' in refs:
        with db() as c:
            ja_salva = c.execute("SELECT 1 FROM fontes WHERE url=? AND numero='4'", (url,)).fetchone()
        if not ja_salva:
            _, post, tipo_player, _, _ = refs['4']
            try:
                duplicada = abyss_duplicatas.ja_indexado(
                    url, post, tipo_player, filmeflix_equivalente(url, tipo))
            except sqlite3.Error:
                # Uma falha consultando o outro catálogo não comprova duplicidade.
                pass
            if duplicada:
                del refs['4']
    with db() as c:
        novo_filme = tipo == 'movie' and not c.execute(
            'SELECT 1 FROM titulos WHERE url=?', (url,)).fetchone()
        if tipo != 'episode':
            c.execute('''INSERT INTO titulos(url,nome,imagem,tipo) VALUES (?,?,?,?)
                ON CONFLICT(url) DO UPDATE SET nome=excluded.nome,
                imagem=CASE WHEN excluded.imagem<>'' THEN excluded.imagem ELSE titulos.imagem END,tipo=excluded.tipo''', (url, name, page.image, tipo))
        if tipo == 'episode' and not c.execute('SELECT 1 FROM episodios WHERE url=?', (url,)).fetchone():
            match = _EP_RX.fullmatch(slug(url))
            parents = [x for x in dict.fromkeys(page.links) if tipo_url(x) == 'tv' and match and slug(x) == match.group(1)]
            if len(parents) != 1:
                raise ValueError('Serie do episodio nao identificada')
            parent, _ = enfileirar(c, parents[0], 'tv')
            c.execute('INSERT INTO episodios(url,serie,temporada,numero) VALUES (?,?,?,?)', (url, parent, int(match.group(2)), int(match.group(3))))
        novos = 0
        for link, (t, n) in eps.items():
            ep, _ = enfileirar(c, link, 'episode')
            novos += c.execute('INSERT OR IGNORE INTO episodios(url,serie,temporada,numero) VALUES (?,?,?,?)', (ep, url, t, n)).rowcount
        if page.sources:
            c.execute('DELETE FROM fontes WHERE url=?', (url,))
            c.executemany('INSERT INTO fontes(url,post,tipo,numero,nome) VALUES (?,?,?,?,?)', refs.values())
        c.execute("UPDATE fila SET estado='concluida',tentativas=0,proxima=0,erro='' WHERE url=?", (url,))
        c.execute('UPDATE rc_meta SET atualizado=? WHERE url=?', (time.time(), url))
    if tipo == 'movie':
        resultado = f'Filmes adicionados: {int(novo_filme)}'
    elif tipo == 'tv':
        resultado = f'Episódios adicionados: {novos} de {len(eps)} encontrados'
    else:
        resultado = 'Episódio indexado'
    if tipo != 'tv' or refs:
        resultado += f' | Fontes registradas: {len(refs)}'
    if duplicada:
        resultado += ' | BR 4 ignorado: mesmo arquivo do FilmeFlix'
    log(f'Página: {url}', resultado)


def importar(limite=0, sem_espera=False, stop=None):
    feitos = 0
    while not (stop and stop.is_set()) and (not limite or feitos < limite):
        with db() as c:
            if importacao_pausada(c):
                return False
            row = c.execute("""SELECT url,tipo,tentativas FROM fila INDEXED BY rc_fila_ordem
                WHERE estado='pendente' AND proxima<=? ORDER BY rowid LIMIT 1""", (time.time(),)).fetchone()
            if not row and not c.execute("SELECT 1 FROM fila WHERE estado='pendente' LIMIT 1").fetchone():
                return True
        if not row:
            if sem_espera:
                return False
            if stop:
                stop.wait(30)
            else:
                time.sleep(30)
            continue
        feitos += 1
        try:
            indexar(row[0], row[1])
        except Exception as exc:
            falha('fila', row[0], row[2], exc)
    return False


def pronto(*_):
    if not DB.exists():
        return False
    with db() as c:
        return (config(c, 'rc_mapas_descobertos') == '1'
                and bool(c.execute("SELECT 1 FROM rc_mapas WHERE estado='concluida' LIMIT 1").fetchone())
                and not c.execute("SELECT 1 FROM rc_mapas WHERE estado='pendente' LIMIT 1").fetchone()
                and not c.execute("SELECT 1 FROM fila WHERE estado='pendente' LIMIT 1").fetchone())


def revalidar_series(limite=20):
    with db() as c:
        rows = c.execute("""SELECT f.url FROM fila f LEFT JOIN rc_meta m ON m.url=f.url
          WHERE f.tipo='tv' AND f.estado='concluida' AND COALESCE(m.atualizado,0)<?
          ORDER BY COALESCE(m.atualizado,0),f.url LIMIT ?""", (time.time()-SERIE_TTL, limite)).fetchall()
        for (url,) in rows:
            c.execute("UPDATE fila SET estado='pendente',tentativas=0,proxima=0,erro='' WHERE url=?", (url,))
    return len(rows)


def estado_importacao():
    result = dict(estado='aguardando', mensagem='Aguardando importacao', filmes=0, series=0,
                  episodios=0, referencias=0, total=0, concluidas=0, pendentes=0,
                  erros=0, mapas_total=0, mapas_concluidos=0, mapas_erros=0, pausada=False)
    with _STATE_LOCK:
        ativo, erro = _ATIVO, _ERRO
    if not DB.exists():
        if erro:
            result.update(estado='erro', mensagem=erro)
        return result
    try:
        if not ativo:
            with lock_importacao() as available:
                ativo = not available
        uri = DB.resolve().as_uri() + '?mode=ro'
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=2)) as c:
            counts = dict(c.execute('SELECT estado,count(*) FROM fila GROUP BY estado'))
            titles = dict(c.execute('SELECT tipo,count(*) FROM titulos GROUP BY tipo'))
            tables = {x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            maps = dict(c.execute('SELECT estado,count(*) FROM rc_mapas GROUP BY estado')) if 'rc_mapas' in tables else {}
            result.update(filmes=titles.get('movie', 0), series=titles.get('tv', 0),
                          episodios=c.execute('SELECT count(*) FROM episodios').fetchone()[0],
                          referencias=c.execute('SELECT count(*) FROM fontes').fetchone()[0],
                          total=sum(counts.values()), concluidas=counts.get('concluida',0),
                          pendentes=counts.get('pendente',0), erros=counts.get('erro',0),
                          mapas_total=sum(maps.values()), mapas_concluidos=maps.get('concluida',0),
                          mapas_erros=maps.get('erro',0))
            descobertos = config(c, 'rc_mapas_descobertos') == '1'
            result['pausada'] = importacao_pausada(c)
            suspenso = float(config(c, 'rc_suspenso_ate') or 0) > time.time()
            persistido = config(c, 'rc_ultimo_erro')
        erro = erro or persistido
        total = result['total']; feitas = result['concluidas']; erros = result['erros'] + result['mapas_erros']
        if result['pausada']:
            estado = 'pausando' if ativo else 'pausada'
            texto = 'Pausa solicitada, finalizando a tarefa atual' if ativo else 'Importação pausada'
            result.update(estado=estado, mensagem=f'{texto} · {feitas}/{total} páginas')
        elif suspenso:
            result.update(estado='erro', mensagem='Acesso suspenso; aguarde a janela de nova tentativa')
        elif erro and not ativo:
            result.update(estado='erro', mensagem=erro[:110])
        elif not descobertos or maps.get('pendente',0):
            result.update(estado='importando' if ativo else 'aguardando_importacao', mensagem=f'Mapas: {result["mapas_concluidos"]}/{result["mapas_total"]} | Paginas: {feitas}/{total}')
        elif result['pendentes']:
            result.update(estado='importando' if ativo else 'aguardando_importacao', mensagem=f'Paginas: {feitas}/{total} | Pend.: {result["pendentes"]} | Erros: {erros}')
        elif not result['mapas_concluidos'] or not total:
            result.update(estado='erro', mensagem='Sem catalogo valido; verificar log')
        else:
            result.update(estado='concluido_com_erros' if erros else 'concluido', mensagem=f'{result["filmes"]} filmes | {result["series"]} series | {result["episodios"]} eps. | {erros} erros')
    except (sqlite3.Error, OSError, ValueError) as exc:
        result.update(estado='erro', mensagem='Banco indisponivel: ' + str(exc)[:100])
    return result


def executar(*, limite=0, limite_mapas=0, forcar=False, novidades=False, repetir=False,
             sem_espera=False, stop=None, url=None, tipo=None):
    global _ROBOTS
    with lock_importacao() as acquired:
        if not acquired:
            log('Outra importacao RedeCanais esta em execucao.')
            return False
        estado_local(ativo=True, erro='')
        _ROBOTS = None
        try:
            with db() as c:
                if not url and importacao_pausada(c):
                    return False
                if float(config(c, 'rc_suspenso_ate') or 0) > time.time():
                    raise AcessoSuspenso('Acesso suspenso; respeitando janela de nova tentativa')
                setconfig(c, 'rc_ultimo_erro', '')
                if repetir:
                    for tabela in ('fila', 'rc_mapas'):
                        c.execute(f"UPDATE {tabela} SET estado='pendente',tentativas=0,proxima=0,erro='' WHERE estado='erro'")
            if url:
                indexar(url, tipo)
                return True
            adicionar_mapa(forcar=forcar, limite=limite_mapas, stop=stop,
                           sem_espera=sem_espera, descobrir=novidades)
            if novidades:
                with db() as c:
                    if importacao_pausada(c):
                        return False
                log(f'Series antigas agendadas para revisao: {revalidar_series()}')
            importar(limite, sem_espera=sem_espera, stop=stop)
            s = estado_importacao()
            log(s['mensagem'])
            return pronto()
        except Exception as exc:
            estado_local(erro=exc)
            with db() as c:
                setconfig(c, 'rc_ultimo_erro', str(exc)[:240])
            log(f'Falha: {exc}')
            raise
        finally:
            estado_local(ativo=False)


def novidades():
    if not pronto():
        return False
    return executar(novidades=True, sem_espera=True)


def rotina(trigger, stop):
    # Uma unica rotina do servidor; o lock tambem protege a CLI.
    while not stop.is_set():
        trigger.clear()
        try:
            with db() as c:
                pausada = importacao_pausada(c)
            if pausada:
                trigger.wait(30)
                continue
            atualizar = pronto()
            executar(novidades=atualizar, limite=100,
                     limite_mapas=4, sem_espera=True, stop=stop)
            s = estado_importacao()
            if pronto() or s['estado'] == 'erro':
                espera = 3600
            else:
                # A pausa longa só é necessária se nenhuma página estiver pronta para tentativa.
                with db() as c:
                    pronta = c.execute(
                        "SELECT 1 FROM fila WHERE estado='pendente' AND proxima<=? LIMIT 1",
                        (time.time(),)).fetchone()
                espera = INTERVALO if pronta else 30
        except Exception:
            espera = 3600
        if stop.is_set():
            return
        trigger.wait(espera)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mapa', action='store_true', help='Rever todos os mapas')
    parser.add_argument('--novidades', action='store_true', help='Atualizacao incremental')
    parser.add_argument('--limite', type=int, default=0, help='Maximo de tentativas de paginas (0=todas)')
    parser.add_argument('--limite-mapas', type=int, default=0, help='Maximo de mapas (0=todos)')
    parser.add_argument('--sem-espera', action='store_true', help='Nao aguardar retries futuros')
    parser.add_argument('--repetir-erros', action='store_true', help='Recolocar falhas terminais na fila')
    parser.add_argument('--status', action='store_true', help='Consultar progresso, sem acessar a rede')
    parser.add_argument('--url', help='Indexar uma pagina de metadados')
    parser.add_argument('--tipo', choices=list(TIPOS))
    args = parser.parse_args(argv)
    if args.limite < 0 or args.limite_mapas < 0:
        parser.error('Limites nao podem ser negativos')
    if bool(args.url) != bool(args.tipo):
        parser.error('--url e --tipo devem ser usados juntos')
    if args.status:
        print(json.dumps(estado_importacao(), ensure_ascii=False, indent=2))
        return 0
    try:
        executar(limite=args.limite, limite_mapas=args.limite_mapas, forcar=args.mapa,
                 novidades=args.novidades, repetir=args.repetir_erros, sem_espera=args.sem_espera,
                 url=args.url, tipo=args.tipo)
        return 0
    except KeyboardInterrupt:
        log('Interrompido. A fila foi preservada; execute novamente para retomar.')
        return 130
    except Exception:
        return 1


if __name__ == '__main__':
    sys.exit(main())
