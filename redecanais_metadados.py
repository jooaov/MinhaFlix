"""Read-only catalogue metadata; never resolves or exposes player/media URLs."""
from __future__ import annotations
import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

DB = Path(__file__).resolve().parent / 'redecanais_catalogo.sqlite3'
PREFIX = 'rc-meta:'
# A new version of this key makes old failed metadata lookups eligible again.
VERSAO_CONSULTA = 1


def chave(url):
    return PREFIX + hashlib.sha256(url.encode('utf-8')).hexdigest()


def limpar_nome(nome):
    nome = ' '.join((nome or '').split())
    return re.sub(r'\s*[-\u2013\u2014|:]\s*rede\s*canais\s*$', '', nome, flags=re.I).strip()


def capa_tmdb(url):
    """Only use official TMDB image URLs, never arbitrary remote URLs."""
    try:
        p = urlsplit(url or '')
        if p.scheme == 'https' and p.netloc == 'image.tmdb.org' and re.fullmatch(r'/t/p/(?:original|w\d+)/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)', p.path, re.I) and not p.query and not p.fragment:
            return url
    except ValueError:
        pass
    return ''


def conectar(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)


def listar(path=None, *, paginas=None):
    path = Path(path or DB)
    if not path.is_file() or paginas is not None and not paginas:
        return []
    sql = "SELECT url,nome,tipo,imagem FROM titulos WHERE tipo IN ('movie','tv') AND trim(nome)<>''"
    with closing(conectar(path)) as c:
        if paginas is None:
            rows=c.execute(sql+' ORDER BY url').fetchall()
        else:
            rows=[]
            ordenadas=sorted(paginas)
            for i in range(0,len(ordenadas),400):
                lote=ordenadas[i:i+400]
                rows.extend(c.execute(sql+' AND url IN ('+','.join('?' for _ in lote)+') ORDER BY url',lote))
    result = []
    for url, raw, tipo, image in rows:
        nome = limpar_nome(raw)
        if not nome:
            continue
        ident = chave(url)
        result.append({'id': ident, 'pagina': ident, 'nome': nome, 'tipo': tipo,
                       'fonte': 'RedeCanais', 'redecanais_metadados': True, 'redecanais_pagina': url,
                       'imagem': capa_tmdb(image), 'hash': '', 'link': '', 'direto': False,
                       'idioma': '', 'qualidade': '', 'formato': '', 'episodio': '',
                       'tamanho': '', 'versao': '', 'generos': [], 'genero_ids': []})
    return result


def episodios(paginas, path=None):
    keys = {p for p in paginas if isinstance(p, str) and p.startswith(PREFIX)}
    path = Path(path or DB)
    if not keys or not path.is_file():
        return []
    with closing(conectar(path)) as c:
        series = [url for (url,) in c.execute("SELECT url FROM titulos WHERE tipo='tv'") if chave(url) in keys]
        nums = set()
        for url in series:
            nums.update(c.execute('SELECT temporada,numero FROM episodios WHERE serie=? AND temporada>=0 AND numero>0', (url,)))
    return [{'temporada': t, 'numero': n, 'nome': '', 'sinopse': '', 'imagem': '',
             'versoes': [], 'videos': [], 'historico': None, 'redecanais_metadados': True}
            for t, n in sorted(nums)]


def consulta_valida(info, item):
    return (info.get('rc_versao') == VERSAO_CONSULTA and
            info.get('rc_consulta') == [item['nome'], item['tipo']])


def metadata(item, tmdb, imdb, prioridade=False, cache=None, ratings=None):
    """Requery old RC cache entries; leave all other cached providers untouched."""
    page, name, kind = item['pagina'], item['nome'], item['tipo']
    info = (cache.get(page, {}) if cache is not None else tmdb.resultado(page)).copy()
    if not consulta_valida(info, item):
        tmdb.agendar(page, name, prioridade, tipo_esperado=kind)
        return {'estado': 'pendente', 'tipo': kind}
    if info.get('estado') != 'pronto' or info.get('tipo') != kind:
        return {'estado': 'nao_encontrado', 'tipo': kind}
    # The external ID comes from the official metadata response. Never reuse an
    # old IMDb link for this page unless it agrees with that identifier.
    ident = info.get('imdb_id') or None
    n = (imdb.mapa() if ratings is None else ratings).get(page, {})
    match = bool(ident and n.get('imdb_id') == ident)
    info['nota_tmdb'] = info.get('nota')
    info['nota'] = n.get('nota_imdb') if match else None
    info['nota_imdb'] = info['nota']
    info['imdb_votos'] = n.get('imdb_votos') if match else None
    info['imdb_id'] = ident
    info['imagem'] = capa_tmdb(info.get('imagem'))
    return info


def enriquecer(extras, tmdb, imdb):
    with tmdb.LOCK:
        cache = tmdb.CACHE.copy()
    ratings = imdb.mapa()
    for x in extras:
        info = metadata(x, tmdb, imdb, cache=cache, ratings=ratings)
        if info.get('estado') == 'pronto':
            for k in ('nota', 'nota_tmdb', 'nota_imdb', 'imdb_id', 'imdb_votos', 'duracao', 'data', 'tmdb_id'):
                x[k] = info.get(k)
            x['generos'] = info.get('generos') or []
            x['genero_ids'] = info.get('genero_ids') or []
            x['imagem'] = info.get('imagem') or x['imagem']
            x['rc_aliases'] = [info.get('titulo') or '', info.get('titulo_original') or '']
    return extras


def ano(item):
    d = str(item.get('data') or '')
    if re.match(r'^(19|20)\d{2}', d):
        return int(d[:4])
    m = re.search(r'\((19\d{2}|20\d{2})\)', item.get('nome', ''))
    return int(m.group(1)) if m else None


def nomes(item, regras, cache):
    values = [item.get('nome') or '']
    info = cache.get(item.get('pagina'), {})
    if (not item.get('redecanais_metadados') and info.get('estado') == 'pronto'
            and info.get('tipo') == regras.tipo(item)):
        values.extend([info.get('titulo') or '', info.get('titulo_original') or ''])
    values.extend(item.get('rc_aliases') or [])
    return {n for v in values if (n := regras.normal(regras.nome_base(limpar_nome(v)))) and len(n) >= 4}


def especifico(nome):
    """Missing-year fallback only for distinctive exact multiword titles."""
    words = {w for w in nome.split() if len(w) >= 3 and w not in {'das','dos','the','and','com','por','para','uma','uns','nas','nos'}}
    return len(nome) >= 18 and len(words) >= 3


def agrupar(base_groups, extras, regras, cache_tmdb=None):
    """Never merge existing groups. Only attach uniquely matched metadata.

    Prefer identical official IDs, then exact title/type/year. If a year is
    missing, allow only a unique distinctive exact title/type and no conflicting
    ID or known year. Short/ambiguous names stay separate.
    """
    cache = cache_tmdb or {}
    groups = [list(g) for g in base_groups]
    ids, titles, years, tmdb_ids = {}, {}, {}, {}
    for i, group in enumerate(groups):
        for x in group:
            tipo = regras.tipo(x)
            if tipo not in ('movie', 'tv'):
                continue
            ident = x.get('imdb_id')
            if ident:
                ids.setdefault((tipo, ident), set()).add(i)
            info = cache.get(x.get('pagina'), {})
            tid = x.get('tmdb_id') or (info.get('tmdb_id') if info.get('tipo') == tipo else None)
            if tid:
                tmdb_ids.setdefault((tipo, tid), set()).add(i)
            y = ano(x)
            for n in nomes(x, regras, cache):
                titles.setdefault((tipo, n), set()).add(i)
                if y:
                    years.setdefault((tipo, n, y), set()).add(i)
    for x in extras:
        tipo, ident, y, tid = regras.tipo(x), x.get('imdb_id'), ano(x), x.get('tmdb_id')
        ns = nomes(x, regras, {})
        by_id = set(ids.get((tipo, ident), ())) if ident else set()
        if tid:
            by_id.update(tmdb_ids.get((tipo, tid), ()))
        matches = by_id
        if not matches and y:
            matches = set().union(*(years.get((tipo, n, y), set()) for n in ns))
        if not matches:
            # Count all same-name groups, even when a year is missing. A
            # distinctive alias must identify only one group across all aliases.
            candidates = set().union(*(titles.get((tipo, n), set()) for n in ns))
            if len(candidates) == 1 and any(especifico(n) and titles.get((tipo, n)) == candidates for n in ns):
                matches = candidates
        if len(matches) != 1:
            groups.append([x]); continue
        i = next(iter(matches))
        peers = groups[i]
        known_ids = {v.get('imdb_id') for v in peers if v.get('imdb_id')}
        known_years = {ano(v) for v in peers if ano(v)}
        known_tmdb = set()
        for v in peers:
            info = cache.get(v.get('pagina'), {})
            vt = v.get('tmdb_id') or (info.get('tmdb_id') if info.get('tipo') == tipo else None)
            if vt:
                known_tmdb.add(vt)
        if ((ident and known_ids and ident not in known_ids) or
            (tid and known_tmdb and tid not in known_tmdb) or
            (y and known_years and y not in known_years and not by_id)):
            groups.append([x]); continue
        # A missing or conflicting cover cannot change the existing group's
        # poster or primary ID. Use the existing official poster for this entry.
        if not x.get('imagem'):
            x['imagem'] = next((v['imagem'] for v in peers if capa_tmdb(v.get('imagem'))), '')
        peers.append(x)
    lookup = {x['pagina']: group for group in groups for x in group}
    return groups, lookup


def combinar_episodios(existentes, extras):
    lookup = {(ep['temporada'], ep['numero']): dict(ep) for ep in existentes}
    for ep in extras:
        key = ep['temporada'], ep['numero']
        if key in lookup:
            lookup[key]['redecanais_metadados'] = True
        else:
            lookup[key] = dict(ep)
    return [lookup[k] for k in sorted(lookup)]
