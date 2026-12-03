"""Inspeciona e extrai ZIP/RAR com validação de caminhos e sem sobrescrever."""
import os, re, shutil, stat, tempfile, zipfile
from pathlib import Path, PureWindowsPath
import rarfile
rarfile.UNRAR_TOOL=r'C:\Program Files\WinRAR\UnRAR.exe'

def suportado(path): return path.suffix.lower() in ('.zip','.rar')

def caminho_seguro(nome):
    nome=nome.replace('\\','/')
    p=PureWindowsPath(nome)
    if not nome or p.is_absolute() or p.drive or any(x in ('..','') or ':' in x for x in p.parts):raise ValueError('O arquivo compactado contém um caminho inválido.')
    if any(x.rstrip(' .') != x for x in p.parts):raise ValueError('O arquivo compactado contém um nome inválido no Windows.')
    return p

def extrair(arquivo):
    arquivo=Path(arquivo)
    if not arquivo.is_file() or not suportado(arquivo):raise ValueError('Arquivo compactado não encontrado ou formato não suportado.')
    destino=arquivo.parent / arquivo.stem
    if destino.exists():raise ValueError('A pasta de destino já existe: '+str(destino))
    if arquivo.suffix.lower()=='.zip':
        pacote=zipfile.ZipFile(arquivo)
        infos=pacote.infolist()
        def inseguro(i):return stat.S_ISLNK(i.external_attr >> 16) or bool(i.flag_bits & 1)
        total=sum(x.file_size for x in infos)
    else:
        pacote=rarfile.RarFile(arquivo)
        infos=pacote.infolist()
        def inseguro(i):return i.is_symlink() or bool(i.file_redir) or bool(i.needs_password())
        total=sum(x.file_size for x in infos)
        if pacote.needs_password():raise ValueError('Arquivos protegidos por senha não são suportados.')
        if pacote.volumelist() and len(pacote.volumelist())>1:raise ValueError('Arquivos RAR divididos em partes não são suportados.')
    try:
        nomes=set()
        for i in infos:
            p=caminho_seguro(i.filename)
            if inseguro(i):raise ValueError('O arquivo contém links ou conteúdo protegido por senha.')
            key=str(p).casefold()
            if key in nomes:raise ValueError('O arquivo contém nomes duplicados.')
            nomes.add(key)
        if total>shutil.disk_usage(arquivo.parent).free:raise ValueError('Espaço em disco insuficiente para extrair.')
        # Extract into a private sibling folder; publish only after success.
        raiz=arquivo.parent.resolve()
        temporario=Path(tempfile.mkdtemp(prefix='.extraindo_',dir=raiz)).resolve()
        if temporario.parent!=raiz:raise ValueError('Pasta temporária inválida.')
        try:
            pacote.extractall(temporario)
            if destino.exists():raise ValueError('A pasta de destino já existe: '+str(destino))
            os.rename(temporario,destino)
            return str(destino)
        finally:
            if temporario.exists() and temporario.parent==raiz and temporario.name.startswith('.extraindo_'):
                shutil.rmtree(temporario)
    finally:pacote.close()
