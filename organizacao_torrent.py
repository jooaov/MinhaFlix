"""Identificação conservadora de episódios e pacotes de torrent."""
import re
from pathlib import PurePath
import catalogo_grupos


def episodio_arquivo(caminho, item):
    nome=str(caminho).replace('\\','/')
    base=nome.rsplit('/',1)[-1]
    padroes=(r'(?i)\bS(\d{1,2})[ ._-]*E(\d{1,3})(?!\d)',r'(?i)\bT(\d{1,2})[ ._-]*E(\d{1,3})(?!\d)',r'(?i)\b(\d{1,2})x(\d{1,3})(?!\d)')
    for padrao in padroes:
        m=re.search(padrao,base)
        if m:return int(m[1]),int(m[2])
    temporada=catalogo_grupos.temporada(item)
    if not temporada:
        m=re.search(r'(?i)(?:season|temporada)[ ._-]*(\d{1,2})|\bS(\d{1,2})\b',nome.rsplit('/',1)[0])
        if m:temporada=int(next(x for x in m.groups() if x))
    if not temporada:return None
    m=re.search(r'(?i)\b(?:ep(?:is[oó]dio)?)[ ._-]*(\d{1,3})(?!\d)',base)
    if not m:m=re.search(r'\s-\s(\d{1,3})(?:\s|\.|\[|$)',base)
    if m and int(m[1])>0:return temporada,int(m[1])
    return None


def pacote(item):
    if item.get('direto'):return False
    text=' '.join(str(item.get(k) or '') for k in ('nome','versao','episodio','formato'))
    if re.search(r'(?i)(?:S\d{1,2}E\d{1,3}|\b(?:ep(?:is[oó]dio)?)\s*\d+)\s*[-–]\s*(?:E|ep)?\d+',text):return True
    return bool(catalogo_grupos.temporada(item) and not re.search(r'(?i)\b(?:S\d{1,2}[ ._-]*E\d{1,3}|T\d{1,2}[ ._-]*E\d{1,3}|\d{1,2}x\d{1,3}|ep(?:is[oó]dio)?\s*\d+)',text))
