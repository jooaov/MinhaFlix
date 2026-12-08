"""Entrega arquivos públicos do Drive para o player web de filmes manuais."""
import hashlib
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path

DB = Path(__file__).with_name('filmes_manuais.sqlite3')
ID = r'[A-Za-z0-9_-]{1,160}'

MAX_LEGENDA = 2 * 1024 * 1024
CAMINHO = re.compile(r'/manual-drive/([A-Za-z0-9_-]{1,160})/(video\.mp4|legenda\.vtt)')
TIMECODE = re.compile(r'^(\d{1,3}:\d{2}:\d{2})[,.](\d{3})\s*-->\s*(\d{1,3}:\d{2}:\d{2})[,.](\d{3})(?:[ \t].*)?$', re.M)


class SemRedirecionamento(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def abrir(ident, recurso='', intervalo=None):
    parametros = {'id': ident, 'export': 'download', 'confirm': 't'}
    if recurso:
        parametros['resourcekey'] = recurso
    headers = {'Accept-Encoding': 'identity'}
    if intervalo:
        headers['Range'] = intervalo
    url = 'https://drive.usercontent.google.com/download?' + urllib.parse.urlencode(parametros)
    return urllib.request.build_opener(SemRedirecionamento()).open(
        urllib.request.Request(url, headers=headers), timeout=20)


def referencia(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or u.netloc != 'drive.google.com':
        raise ValueError('Cole um link público do Google Drive.')
    query = urllib.parse.parse_qs(u.query)
    pasta = re.fullmatch(r'/drive/(?:u/\d+/)?folders/(' + ID + r')/?', u.path)
    arquivo = re.fullmatch(r'/file/d/(' + ID + r')(?:/(?:view|preview|edit))?/?', u.path)
    ident = (pasta or arquivo).group(1) if pasta or arquivo else (
        query.get('id', [''])[0] if u.path in ('/open', '/uc') else '')
    recurso = query.get('resourcekey', [''])[0]
    if not re.fullmatch(ID, ident) or (recurso and not re.fullmatch(ID, recurso)):
        raise ValueError('Use o link de um arquivo ou pasta do Drive.')
    return ident, recurso, bool(pasta)


class ArquivosDaPasta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.link = ''
        self.nome = None
        self.arquivos = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a':
            self.link = a.get('href') or ''
        if tag == 'div' and 'flip-entry-title' in a.get('class', '').split():
            self.nome = ''

    def handle_data(self, data):
        if self.nome is not None:
            self.nome += data

    def handle_endtag(self, tag):
        if tag == 'div' and self.nome is not None:
            self.arquivos[self.link] = self.nome.strip()
            self.nome = None


def arquivos_da_pasta(ident, recurso):
    query = {'id': ident}
    if recurso:
        query['resourcekey'] = recurso
    url = 'https://drive.google.com/embeddedfolderview?' + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={'User-Agent': 'CatalogoPessoal/1.0'})
    with urllib.request.build_opener(SemRedirecionamento()).open(req, timeout=20) as r:
        parser = ArquivosDaPasta()
        parser.feed(r.read(2 * 1024 * 1024).decode('utf-8', 'replace'))
    videos = [url for url, nome in parser.arquivos.items() if nome.lower().endswith('.mp4')]
    legendas = [url for url, nome in parser.arquivos.items() if nome.lower().endswith('.srt')]
    if len(videos) != 1:
        raise ValueError('A pasta precisa ter um único MP4. Se tiver vários, cole o link do arquivo que quer adicionar.')
    return videos[0], legendas[0] if len(legendas) == 1 else ''


def db():
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute('''CREATE TABLE IF NOT EXISTS filmes (
        id TEXT PRIMARY KEY, hash TEXT UNIQUE NOT NULL, nome TEXT NOT NULL, pagina TEXT UNIQUE NOT NULL,
        url TEXT NOT NULL, drive_id TEXT NOT NULL, recurso TEXT NOT NULL, legenda_url TEXT NOT NULL,
        legenda TEXT NOT NULL, imdb_id TEXT NOT NULL, atualizado REAL NOT NULL)''')
    return c


def salvar(dados):
    nome = str(dados.get('nome') or '').strip()
    url = str(dados.get('url') or '').strip()
    legenda_url = str(dados.get('legenda') or '').strip()
    imdb_id = str(dados.get('imdb') or '').strip()
    if not nome or len(nome) > 160:
        raise ValueError('Informe o título e, se souber, o ano entre parênteses.')
    if imdb_id and not re.fullmatch(r'tt\d{7,12}', imdb_id):
        raise ValueError('Use o identificador IMDb, por exemplo tt0286751.')
    ident, recurso, pasta = referencia(url)
    try:
        if pasta:
            video_url, srt_url = arquivos_da_pasta(ident, recurso)
            ident, recurso, _ = referencia(video_url)
            legenda_url = legenda_url or srt_url
        with abrir(ident, recurso, 'bytes=0-31') as r:
            if r.status != 206 or r.headers.get_content_type() != 'video/mp4':
                raise ValueError('O Drive precisa disponibilizar um MP4 público com acesso ao arquivo.')
        legenda = ''
        if legenda_url:
            leg_id, leg_recurso, pasta_leg = referencia(legenda_url)
            if pasta_leg:
                raise ValueError('Cole o link do arquivo SRT, sem usar o link da pasta.')
            with abrir(leg_id, leg_recurso) as r:
                if r.headers.get_content_type() == 'text/html':
                    raise ValueError('O Drive não disponibilizou a legenda.')
                raw = r.read(MAX_LEGENDA + 1)
                if len(raw) > MAX_LEGENDA:
                    raise ValueError('A legenda excede 2 MB.')
                legenda = converter_legenda(raw)
    except OSError as exc:
        raise ValueError('O Drive não disponibilizou o vídeo ou a legenda. Confira o compartilhamento dos arquivos.') from exc
    h = hashlib.sha1(('manual-drive:' + ident).encode()).hexdigest()
    vid = hashlib.sha256(('animefire\n' + h).encode()).hexdigest()
    pagina = 'https://drive.google.com/file/d/' + ident + '/view'
    with closing(db()) as c, c:
        c.execute('INSERT OR REPLACE INTO filmes VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                  (vid,h,nome,pagina,url,ident,recurso,legenda_url,legenda,imdb_id,time.time()))
    return pagina


def remover(vid):
    with closing(db()) as c, c:
        c.execute('DELETE FROM filmes WHERE id=?', (vid,))


def buscar(valor, campo='id'):
    if not DB.exists():
        return None
    if campo not in ('id', 'pagina', 'hash'):
        raise ValueError('Identificador inválido.')
    with closing(db()) as c:
        return c.execute(f'SELECT * FROM filmes WHERE {campo}=?', (valor,)).fetchone()


def cadastrados():
    if not DB.exists():
        return []
    with closing(db()) as c:
        return [dict(row) for row in c.execute('''SELECT id,hash,nome,pagina,url,legenda_url AS legenda,imdb_id
            FROM filmes ORDER BY atualizado DESC''')]


def itens():
    return [dict(id=r['id'], nome=r['nome'], pagina=r['pagina'], hash=r['hash'], fonte='Google Drive',
                 tipo='movie', direto=True, manual_drive=True, manual_imdb=r['imdb_id'], imagem='',
                 episodio='', idioma='', qualidade='', formato='MP4', tamanho='', versao='', link='')
            for r in cadastrados()]


def legenda_item(pagina):
    filme = buscar(pagina, 'pagina')
    if filme and filme['legenda']:
        return {'id': filme['id'], 'nome': 'Português (Brasil) · Google Drive'}


def contexto_video(item):
    return dict(titulo=item['nome'], pagina=item['pagina'], fonte=item['fonte'],
                imagem=item['imagem'], episodio='', arquivo='Google Drive.mp4', hash=item['hash'])


def destino(item, base):
    return Path(base) / 'Google Drive' / (item['hash'] + '.mp4')


def baixar(item, base, stop, diretos):
    h = item['hash']
    path = destino(item, base)
    partial = path.with_suffix('.part')
    progresso = 0
    try:
        filme = buscar(item['pagina'], 'pagina')
        if not filme:
            raise ValueError('Filme removido do catálogo.')
        path.parent.mkdir(parents=True, exist_ok=True)
        offset = partial.stat().st_size if partial.exists() else 0
        with abrir(filme['drive_id'], filme['recurso'], f'bytes={offset}-' if offset else None) as r:
            if r.headers.get_content_type() != 'video/mp4':
                raise ValueError('O Drive não disponibilizou o MP4.')
            tamanho = int(r.headers['Content-Length'])
            if r.status == 206:
                m = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', r.headers.get('Content-Range', ''))
                if not m or int(m[1]) != offset:
                    raise ValueError('O Drive devolveu um intervalo inválido.')
                tamanho = int(m[3])
            else:
                offset = 0
            ultimo = 0.0
            with partial.open('ab' if offset else 'wb') as f:
                while not stop.is_set() and (chunk := r.read(1024 * 1024)):
                    f.write(chunk)
                    offset += len(chunk)
                    progresso = min(1, offset / tamanho) if tamanho else 0
                    agora = time.monotonic()
                    if agora - ultimo >= 1:
                        diretos.salvar(h, 'downloading', progresso)
                        ultimo = agora
        if offset == tamanho and tamanho:
            os.replace(partial, path)
            diretos.salvar(h, 'complete', 1)
        elif stop.is_set():
            diretos.salvar(h, 'pausedDL', progresso)
        else:
            raise ValueError('O download do MP4 ficou incompleto.')
    except Exception as exc:
        diretos.salvar(h, 'error', progresso, str(exc))
    finally:
        with diretos.LOCK:
            diretos.RUNNING.pop(h, None)


def converter_legenda(dados):
    try:
        texto = dados.decode('utf-8-sig')
    except UnicodeDecodeError:
        texto = dados.decode('cp1252')
    texto = texto.replace('\r\n', '\n').replace('\r', '\n')
    texto, total = TIMECODE.subn(r'\1.\2 --> \3.\4', texto)
    if not total:
        raise ValueError('O arquivo não contém uma legenda SRT válida.')
    return 'WEBVTT\n\n' + texto.strip() + '\n'


def servir(handler, caminho, query):
    match = CAMINHO.fullmatch(caminho)
    if not match:
        return handler.reply(404, 'Arquivo não encontrado.')
    ident, arquivo = match.groups()
    legenda = arquivo == 'legenda.vtt'
    recurso = urllib.parse.parse_qs(query).get('resourcekey', [''])[0]
    return servir_arquivo(handler, ident, recurso, legenda)


def servir_arquivo(handler, ident, recurso, legenda=False):
    if recurso and not re.fullmatch(ID, recurso):
        return handler.reply(400, 'Chave de compartilhamento inválida.')
    intervalo = None if legenda else handler.headers.get('Range')
    if intervalo:
        if not re.fullmatch(r'bytes=(?:[0-9]{1,20}-[0-9]{0,20}|-[0-9]{1,20})', intervalo):
            return handler.reply(416, 'Intervalo inválido.')
    try:
        resposta = abrir(ident, recurso, intervalo)
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code == 416:
                faixa = exc.headers.get('Content-Range', '')
                cabecalhos = (('Content-Range', faixa),) if re.fullmatch(r'bytes \*/[0-9]+', faixa) else ()
                return handler.reply(416, 'Intervalo indisponível.', headers=cabecalhos)
        return handler.reply(502, 'O Drive não disponibilizou este arquivo para download.')
    except OSError:
        return handler.reply(502, 'Não foi possível acessar o arquivo no Drive.')

    with resposta:
        tipo = resposta.headers.get_content_type()
        if legenda:
            if tipo == 'text/html':
                return handler.reply(502, 'O Drive não disponibilizou a legenda.')
            try:
                dados = resposta.read(MAX_LEGENDA + 1)
                if len(dados) > MAX_LEGENDA:
                    raise ValueError('A legenda excede 2 MB.')
                vtt = converter_legenda(dados)
            except (ValueError, UnicodeError):
                return handler.reply(422, 'A legenda do Drive não é um SRT válido de até 2 MB.')
            except OSError:
                return handler.reply(502, 'Não foi possível ler a legenda no Drive.')
            return handler.reply(200, vtt, 'text/vtt; charset=utf-8',
                                 headers=(('X-Content-Type-Options', 'nosniff'),))
        if tipo != 'video/mp4':
            return handler.reply(502, 'O Drive não entregou um vídeo MP4.')
        handler.send_response(resposta.status)
        handler.send_header('Content-Type', 'video/mp4')
        handler.send_header('X-Content-Type-Options', 'nosniff')
        handler.send_header('Cache-Control', 'no-store')
        for nome in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
            valor = resposta.headers.get(nome)
            if valor:
                handler.send_header(nome, valor)
        try:
            handler.end_headers()
            while trecho := resposta.read(256 * 1024):
                handler.wfile.write(trecho)
        except OSError:
            pass
