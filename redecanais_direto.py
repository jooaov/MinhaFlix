"""Opções BR 4 do RedeCanais para o motor de fontes diretas."""
import hashlib
import re
from contextlib import closing

import redecanais_metadados as catalogo

SELECT = """
SELECT f.url,f.post,f.tipo,t.url,t.nome,t.imagem,t.tipo,e.temporada,e.numero
FROM fontes f LEFT JOIN episodios e ON e.url=f.url
JOIN titulos t ON t.url=coalesce(e.serie,f.url)
WHERE f.numero='4' AND f.tipo IN ('movie','tv') AND
      (t.tipo='movie' OR e.url IS NOT NULL)
"""


def opcao(row):
    url, post, tipo, pagina, nome, imagem, obra, temporada, numero = row
    if not re.fullmatch(r'[1-9][0-9]{0,17}', post):
        return None
    temporada, numero = temporada or 0, numero or 0
    ident = f'rc-br4:{tipo}:{post}'
    prefixo = 'cafe04' + ('0' if tipo == 'movie' else '1') + f'{int(post):015x}'
    chave = prefixo + hashlib.sha256(url.encode()).hexdigest()[:40-len(prefixo)]
    return dict(id=ident, hash=chave, pagina=catalogo.chave(pagina),
                nome=catalogo.limpar_nome(nome), imagem=catalogo.capa_tmdb(imagem),
                tipo=obra, temporada=temporada, numero=numero,
                episodio=f'T{temporada:02} E{numero:03}' if numero else '',
                fonte='RedeCanais', provedor='AbyssPlayer', idioma='Dublado',
                formato='MP4', qualidade='', tamanho='', versao='Servidor BR 4',
                link='', direto=True, redecanais_url=url, redecanais_post=post,
                redecanais_tipo=tipo)


def fontes(grupo):
    paginas = [x['redecanais_pagina'] for x in grupo if x.get('redecanais_pagina')]
    if not paginas or not catalogo.DB.is_file():
        return []
    with closing(catalogo.conectar(catalogo.DB)) as c:
        rows = c.execute(SELECT + ''' AND EXISTS (
                         SELECT 1 FROM rc_video_verificado v
                         WHERE v.url=f.url AND v.post=f.post AND v.ok=1)
                         AND coalesce(e.serie,f.url) IN (''' +
                         ','.join('?' for _ in paginas) + ')', paginas)
        return [item for row in rows if (item := opcao(row))]


def paginas_reproduziveis():
    if not catalogo.DB.is_file():
        return set()
    with closing(catalogo.conectar(catalogo.DB)) as c:
        return {pagina for (pagina,) in c.execute("""
            SELECT DISTINCT t.url FROM rc_video_verificado v
            JOIN fontes f ON f.url=v.url AND f.post=v.post AND f.numero='4'
            LEFT JOIN episodios e ON e.url=f.url
            JOIN titulos t ON t.url=coalesce(e.serie,f.url)
            WHERE v.ok=1 AND (t.tipo='movie' OR e.url IS NOT NULL)
        """)}


def localizar(ident, por_hash=False):
    if por_hash:
        if not re.fullmatch(r'cafe04[01][0-9a-f]{33}', ident):
            return None
        tipo = 'movie' if ident[6] == '0' else 'tv'
        post = str(int(ident[7:22], 16))
    else:
        match = re.fullmatch(r'rc-br4:(movie|tv):([1-9][0-9]{0,17})', ident)
        if not match:
            return None
        tipo, post = match.groups()
    if not catalogo.DB.is_file():
        return None
    with closing(catalogo.conectar(catalogo.DB)) as c:
        for row in c.execute(SELECT + ' AND f.post=? AND f.tipo=?', (post, tipo)):
            item = opcao(row)
            if item and item['hash' if por_hash else 'id'] == ident:
                return item
    return None
