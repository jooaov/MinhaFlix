"""Compara o identificador do vídeo Abyss nas fontes da mesma obra."""
import hashlib
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import filmeflix_extrator
import redecanais_player
import coletar_filmeflix

_lock = threading.Lock()
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='comparar-abyss')
_pendentes = set()
_cache = {}
_db_path = Path(__file__).with_name('abyss_identidades.sqlite3')


def _db():
    con = sqlite3.connect(_db_path, timeout=2)
    con.execute('CREATE TABLE IF NOT EXISTS identidades (id TEXT PRIMARY KEY, valor TEXT NOT NULL, ate REAL NOT NULL)')
    return con


def identidade(embed):
    url = urlsplit(embed)
    if url.scheme != 'https' or url.hostname not in ('player.abyssplayer.com', 'embedplayabyss.top'):
        return ''
    valor = parse_qs(url.query).get('v', [''])[0]
    if not valor and url.hostname == 'player.abyssplayer.com':
        valor = url.path.strip('/')
    return valor if re.fullmatch(r'[A-Za-z0-9_-]{1,100}', valor) else ''


def _resolver(item):
    valor = ''
    try:
        if item.get('redecanais_url'):
            fonte = redecanais_player.resolver(item['redecanais_url'], item['redecanais_post'],
                                               item['redecanais_tipo'])
            valor = identidade(fonte['embed'])
        else:
            url = item['filmeflix_url']
            for opcao in filmeflix_extrator.opcoes(url):
                if opcao['numero'] == item['filmeflix_player']:
                    valor = identidade(filmeflix_extrator.embed_player(url, opcao, verificar=False))
                    break
    except Exception:
        # Em caso de erro, deixe ambas as fontes disponíveis e tente mais tarde.
        pass
    finally:
        ate = time.time() + (86400 if valor else 900)
        try:
            with closing(_db()) as con, con:
                con.execute('INSERT OR REPLACE INTO identidades VALUES (?,?,?)',
                            (item['id'], valor, ate))
        except sqlite3.Error:
            pass
        with _lock:
            _pendentes.discard(item['id'])
            if len(_cache) >= 4096:
                _cache.pop(next(iter(_cache)))
            _cache[item['id']] = (valor, ate)
    return valor


def _consultar(item, aguardar=False):
    with _lock:
        chave = item['id']
        resultado = _cache.get(chave)
        if resultado and resultado[1] > time.time():
            return resultado[0]
        if resultado is None and _db_path.is_file():
            try:
                with closing(_db()) as con:
                    salvo = con.execute('SELECT valor,ate FROM identidades WHERE id=? AND ate>?',
                                        (chave, time.time())).fetchone()
                if salvo:
                    if len(_cache) >= 4096:
                        _cache.pop(next(iter(_cache)))
                    _cache[chave] = salvo
                    return salvo[0]
            except sqlite3.Error:
                pass
        if chave in _pendentes or len(_pendentes) >= 8:
            return ''
        if not aguardar:
            _pendentes.add(chave)
            _worker.submit(_resolver, item)
            return ''
        _pendentes.add(chave)
    return _resolver(item)


def ja_indexado(url, post, tipo, caminho_filmeflix):
    """Confirma um duplicado antes de salvar a nova opção do RedeCanais."""
    if not caminho_filmeflix or not coletar_filmeflix.DB.is_file():
        return False
    pagina = coletar_filmeflix.BASE + caminho_filmeflix
    with coletar_filmeflix.db() as c:
        opcoes = c.execute(
            "SELECT url,numero FROM players WHERE url IN (?,?) AND provedor='AbyssPlayer'",
            (pagina, pagina.rstrip('/'))).fetchall()
    if not opcoes:
        return False
    # Resolva primeiro as opções que já existem no FilmeFlix.
    encontrados = set()
    for endereco, numero in opcoes:
        ident = hashlib.sha256(f'filmeflix:{endereco}:{numero}'.encode()).hexdigest()
        valor = _consultar(dict(id=ident, filmeflix_url=endereco,
                                filmeflix_player=numero), aguardar=True)
        if valor:
            encontrados.add(valor)
    if not encontrados:
        return False
    arquivo = _consultar(dict(id=f'rc-br4:{tipo}:{post}', redecanais_url=url,
                              redecanais_post=post, redecanais_tipo=tipo), aguardar=True)
    return bool(arquivo and arquivo in encontrados)


def revisar_registradas():
    """Preenche o cache de comparação para as fontes já importadas."""
    import catalogo_grupos
    import coletar_redecanais as rc
    import indexar_filmeflix_players
    from redecanais_metadados import limpar_nome

    with rc.db() as con:
        fontes = con.execute("""
            SELECT f.url,f.post,f.tipo,p.tipo,coalesce(t.nome,'') FROM fontes f
            JOIN fila p ON p.url=f.url LEFT JOIN titulos t ON t.url=f.url
            WHERE f.numero='4'
            ORDER BY f.url
        """).fetchall()
    def chave(nome):
        return catalogo_grupos.normal(catalogo_grupos.nome_base(limpar_nome(nome)))

    with coletar_filmeflix.db() as con:
        movies = con.execute("SELECT pagina,nome FROM titulos WHERE tipo='movie'").fetchall()
        paginas = {url.rstrip('/'): url for (url,) in con.execute(
            "SELECT url FROM episodios UNION SELECT pagina FROM titulos WHERE tipo='movie'")}
        verificadas = {url for (url,) in con.execute(
            "SELECT url FROM players_verificados WHERE estado='ok'")}
    nomes = {}
    for pagina, nome in movies:
        nomes.setdefault(chave(nome), []).append(pagina)
    candidatos = []
    for url, post, tipo, categoria, nome in fontes:
        caminho = rc.filmeflix_equivalente(url, categoria)
        pagina = paginas.get((coletar_filmeflix.BASE + caminho).rstrip('/'))
        por_nome = nomes.get(chave(nome), ()) if nome else ()
        if not pagina and len(por_nome) == 1:
            pagina = por_nome[0]
        if pagina:
            candidatos.append((url, post, tipo, pagina))
    print(f'{len(fontes)} fontes BR 4 no índice. {len(candidatos)} com candidato no FilmeFlix.', flush=True)
    duplicadas = falhas = 0
    for i, (url, post, tipo, pagina) in enumerate(candidatos, 1):
        try:
            if pagina not in verificadas:
                indexar_filmeflix_players.indexar(pagina)
                verificadas.add(pagina)
            caminho = pagina.removeprefix(coletar_filmeflix.BASE)
            duplicada = ja_indexado(url, post, tipo, caminho)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
            falhas += 1
            print(f'[{i}/{len(candidatos)}] {url}\nFalha na comparação: {exc}', flush=True)
        else:
            duplicadas += int(duplicada)
            resultado = 'Mesmo arquivo do FilmeFlix' if duplicada else 'Duplicidade não confirmada'
            print(f'[{i}/{len(candidatos)}] {url}\n{resultado}', flush=True)
        time.sleep(2)
    print(f'Revisão concluída. Duplicadas confirmadas: {duplicadas}. Falhas: {falhas}.', flush=True)


if __name__ == '__main__':
    revisar_registradas()


def filtrar(fontes, downloads):
    """Mantém o FilmeFlix quando ambos apontam para o mesmo vídeo."""
    filmeflix = {}
    for item in fontes:
        if item.get('provedor') == 'AbyssPlayer' and item.get('filmeflix_player'):
            posicao = (item.get('temporada'), item.get('numero'))
            filmeflix.setdefault(posicao, []).append(item)
    duplicadas = set()
    for item in fontes:
        if not item.get('redecanais_url') or item['hash'] in downloads:
            continue
        posicao = (item.get('temporada'), item.get('numero'))
        alternativas = filmeflix.get(posicao, ())
        if not alternativas:
            continue
        abyss = _consultar(item)
        outros = [_consultar(fonte) for fonte in alternativas]
        if abyss and abyss in outros:
            duplicadas.add(item['id'])
    return [item for item in fontes if item['id'] not in duplicadas]
