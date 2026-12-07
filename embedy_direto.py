"""Catálogo de filmes validados e resolução do HLS público do Player 6."""
import hashlib
import json
import re
import sqlite3
import urllib.error
import urllib.request
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

BASE = 'https://embedyplayer.xyz'
HOST_VIDEO = 'comprarebom.xyz'
DB = Path(__file__).with_name('embedy_catalogo.sqlite3')
PILOTO = 'tt0117571'
PAGINA = f'{BASE}/embed/{PILOTO}'
UA = 'Mozilla/5.0'
PADRAO_ID = r'(?:tt[0-9]{5,12}|[0-9]{1,10})'
PADRAO_EP = rf'{PADRAO_ID}/[1-9][0-9]{{0,3}}/[1-9][0-9]{{0,3}}'


class SemVideo(ValueError):
    """A página responde, mas não oferece um Player 6 utilizável."""


class Pagina(HTMLParser):
    def __init__(self):
        super().__init__()
        self.metadados = {}
        self.h1 = ''
        self.titulo_ativo = False
        self.botao = None
        self.rotulo = ''
        self.player6 = None
        self.config = ''
        self.config_ativa = False
        self.cartoes = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'meta' and a.get('property', '').startswith('og:'):
            self.metadados[a['property']] = a.get('content', '')
        elif tag == 'h1':
            self.titulo_ativo = True
        elif tag == 'button':
            self.botao = a.get('data-src')
            self.rotulo = ''
        elif tag == 'script' and a.get('id') == 'player-config':
            self.config_ativa = True
        elif tag == 'article' and a.get('data-link1'):
            self.cartoes.append(a['data-link1'])

    def handle_endtag(self, tag):
        if tag == 'h1':
            self.titulo_ativo = False
        elif tag == 'button':
            if self.botao and self.rotulo.strip() == '#Player 6':
                self.player6 = self.botao
            self.botao = None
        elif tag == 'script':
            self.config_ativa = False

    def handle_data(self, data):
        if self.titulo_ativo:
            self.h1 += data
        if self.botao:
            self.rotulo += data
        if self.config_ativa:
            self.config += data


def obter(url, referer=None, limite=4_000_000):
    headers = {'User-Agent': UA}
    if referer:
        headers['Referer'] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resposta:
        if urlsplit(resposta.url).netloc != urlsplit(url).netloc:
            raise ValueError('Redirecionamento para um domínio inesperado.')
        dados = resposta.read(limite + 1)
        if len(dados) > limite:
            raise ValueError('Resposta maior do que o permitido.')
    return dados.decode('utf-8', 'replace')


def ler_pagina(url, referer=None):
    dados = Pagina()
    dados.feed(obter(url, referer))
    return dados


def id_catalogo(url):
    u = urlsplit(url)
    match = re.fullmatch(fr'/assistir/filme/({PADRAO_ID})/?', u.path)
    return match[1] if u.scheme == 'https' and u.netloc == 'embedyplayer.xyz' and match else None


def id_episodio(url):
    u = urlsplit(url)
    match = re.fullmatch(fr'/assistir/serie/({PADRAO_EP})/?', u.path)
    return match[1] if u.scheme == 'https' and u.netloc == 'embedyplayer.xyz' and match else None


def episodios_disponiveis(referencia):
    if not re.fullmatch(PADRAO_EP, referencia):
        raise ValueError('Endereço de série inválido.')
    html = obter(f'{BASE}/assistir/serie/{referencia}')
    inicio = re.search(r'\bconst\s+episodesBySeason\s*=\s*', html)
    encontrados = []
    if inicio:
        dados, _ = json.JSONDecoder().raw_decode(html[inicio.end():])
        temporadas = dados.items() if isinstance(dados, dict) else ()
        for temporada, episodios in temporadas:
            if not re.fullmatch(r'[1-9][0-9]{0,3}', temporada) or not isinstance(episodios, list):
                continue
            for ep in episodios:
                numero = ep.get('episode') if isinstance(ep, dict) else None
                if type(numero) is int and 0 < numero < 10000:
                    encontrados.append(f"{referencia.split('/',1)[0]}/{temporada}/{numero}")
    return list(dict.fromkeys([referencia,*encontrados]))


def url_player(url):
    u = urlsplit(url)
    return u.scheme == 'https' and u.netloc == HOST_VIDEO


def configuracao(pagina):
    u = urlsplit(pagina)
    if u.scheme != 'https' or u.netloc != 'embedyplayer.xyz' or not re.fullmatch(fr'/embed/(?:{PADRAO_ID}|{PADRAO_EP})', u.path) or u.query or u.fragment:
        raise ValueError('Página do EmbedyPlayer inválida.')
    try:
        player = ler_pagina(pagina).player6
        if not player or not url_player(player):
            raise SemVideo('Player 6 ausente.')
        config = json.loads(ler_pagina(player, pagina).config or '{}')
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            raise SemVideo('Player 6 indisponível.') from exc
        raise
    if not isinstance(config, dict):
        raise SemVideo('Player 6 sem configuração de vídeo.')
    for url in config.get('urls') or ():
        if isinstance(url, str) and url_player(url) and urlsplit(url).path.endswith('.m3u8'):
            return url, player, str(config.get('publicId') or '')
    raise SemVideo('Player 6 sem uma transmissão HLS.')


def fonte(pagina):
    url, player, _ = configuracao(pagina)
    return url, ['-user_agent', UA, '-headers', f'Referer: {player}\r\n']


def _item(ident, nome, imagem=''):
    partes = ident.split('/')
    serie = len(partes) == 3
    temporada, numero = map(int, partes[1:]) if serie else (0,0)
    obra = partes[0]
    pagina = f'{BASE}/assistir/serie/{obra}/1/1' if serie else f'{BASE}/embed/{ident}'
    chave = f'embedy:{ident}:6'.encode()
    return dict(id=hashlib.sha256(chave).hexdigest(), hash=hashlib.sha1(chave).hexdigest(),
                pagina=pagina, embedy_url=f'{BASE}/embed/{ident}', nome=nome, fonte='EmbedyPlayer',
                provedor='Player 6', tipo='tv' if serie else 'movie', temporada=temporada, numero=numero,
                imdb_id=obra if obra.startswith('tt') else None,
                tmdb_id=int(obra) if obra.isdecimal() else None, direto=True,
                idioma='', qualidade='', imagem=imagem, versao='', formato='HLS',
                tamanho='', episodio=f'T{temporada:02} E{numero:03}' if serie else '', link='')


def episodios_serie(pagina):
    referencia = id_episodio(pagina)
    if not referencia or not DB.is_file():
        return []
    prefixo = referencia.split('/',1)[0] + '/'
    with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        rows = db.execute('SELECT ident,nome,imagem FROM fontes WHERE ident>=? AND ident<?',
                          (prefixo,prefixo+'~')).fetchall()
    itens = [_item(*row) for row in rows]
    return sorted(itens,key=lambda x:(x['temporada'],x['numero']))


def listar():
    if not DB.is_file():
        return [_item(PILOTO, 'Pânico (1996)')]
    with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        rows = db.execute('SELECT ident,nome,imagem FROM fontes').fetchall()
    itens = []
    series = set()
    for ident,nome,imagem in rows:
        item = _item(ident,nome,imagem)
        if item['tipo'] == 'tv':
            pagina = item['pagina']
            if pagina in series:
                continue
            series.add(pagina)
            item.pop('embedy_url')
            item.update(id='embedy-serie:'+pagina, hash='', embedy_serie=True,
                        temporada=0, numero=0, episodio='')
        itens.append(item)
    if not any(row[0] == PILOTO for row in rows):
        itens.append(_item(PILOTO, 'Pânico (1996)'))
    return itens


def localizar(valor, por_hash=False):
    chave = 'hash' if por_hash else 'id'
    piloto = _item(PILOTO, 'Pânico (1996)')
    if DB.is_file():
        with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            row = db.execute(f'SELECT ident,nome,imagem FROM fontes WHERE {chave}=?', (valor,)).fetchone()
        if row:
            return _item(*row)
    return piloto if piloto[chave] == valor else None


def revisao():
    if not DB.is_file():
        return 0
    with closing(sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        return db.execute('SELECT coalesce(max(rowid),0) FROM fontes').fetchone()[0]
