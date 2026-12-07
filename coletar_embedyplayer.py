"""Importação retomável de filmes e episódios verificáveis no Player 6."""
import importacoes
import argparse
import re
import sqlite3
import subprocess
import threading
import time
import urllib.error
import xml.etree.ElementTree as ET
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import embedy_direto as embedy
import redecanais_player

LOG = Path(__file__).with_name('importacao_embedyplayer.log')
LOCK = LOG.with_suffix('.lock')
INTERVALO = 2
INTERVALO_NOVIDADES = 3600


def conectar():
    db = sqlite3.connect(embedy.DB, timeout=15)
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS fontes (
            ident TEXT PRIMARY KEY, nome TEXT NOT NULL, imagem TEXT NOT NULL,
            identidade_video TEXT UNIQUE, id TEXT NOT NULL UNIQUE, hash TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS fila (
            ident TEXT PRIMARY KEY, prioridade INTEGER NOT NULL DEFAULT 0,
            estado TEXT NOT NULL DEFAULT 'pendente', tentativas INTEGER NOT NULL DEFAULT 0,
            proxima REAL NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS fila_pronta ON fila(estado, prioridade DESC, proxima);
        CREATE TABLE IF NOT EXISTS configuracao (chave TEXT PRIMARY KEY, valor INTEGER NOT NULL);
    ''')
    return db


def log(mensagem):
    with LOG.open('a', encoding='utf-8') as arquivo:
        arquivo.write(time.strftime('%Y-%m-%d %H:%M:%S ') + mensagem + '\n')


def _cartoes(html, aba, conversor):
    painel = re.search(fr'\bid=["\']home-{aba}["\']',html)
    if not painel:
        raise ValueError(f'Aba {aba} não encontrada.')
    fim = html.find('</section>',painel.end())
    if fim < 0:
        raise ValueError('Seção Adicionados recentemente incompleta.')
    dados = embedy.Pagina()
    dados.feed(html[html.rfind('<',0,painel.start()):fim])
    return list(dict.fromkeys(ident for url in dados.cartoes if (ident := conversor(url))))


def _agendar_series(db, series, prioridade):
    conflito = '''
        ON CONFLICT(ident) DO UPDATE SET estado='pendente',
           tentativas=CASE WHEN fila.estado='pendente' THEN fila.tentativas ELSE 0 END,
           proxima=CASE WHEN fila.estado='pendente' THEN fila.proxima ELSE 0 END,
           prioridade=max(fila.prioridade,excluded.prioridade)
           WHERE fila.estado<>'pendente' OR fila.prioridade<excluded.prioridade
    '''
    if not prioridade:
        conflito = 'ON CONFLICT(ident) DO NOTHING'
    return db.executemany('INSERT INTO fila(ident,prioridade) VALUES (?,?) ' + conflito,
                          (('serie:'+ident,prioridade) for ident in series)).rowcount


def recentes():
    html = embedy.obter(embedy.BASE + '/api')
    filmes = _cartoes(html,'filmes',embedy.id_catalogo)
    series = _cartoes(html,'series',embedy.id_episodio)
    if not filmes or not series:
        raise ValueError('A seção Adicionados recentemente veio vazia.')
    with closing(conectar()) as db, db:
        total = db.executemany('INSERT OR IGNORE INTO fila (ident,prioridade) VALUES (?,1)',
                               ((ident,) for ident in filmes)).rowcount
        conferir = _agendar_series(db,series,2)
    log(f'Adicionados recentemente: {len(filmes)} filmes | Novos na fila: {total} | '
        f'{len(series)} séries | A conferir: {conferir}')


def sitemap():
    for aba,conversor in (('filmes',embedy.id_catalogo),('series',embedy.id_episodio)):
        chave = 'sitemap_importado' if aba=='filmes' else 'sitemap_series_importado'
        with closing(conectar()) as db:
            if db.execute('SELECT 1 FROM configuracao WHERE chave=?',(chave,)).fetchone():
                continue
        xml = embedy.obter(f'{embedy.BASE}/sitemap-{aba}.xml', limite=20_000_000)
        raiz = ET.fromstring(xml)
        ids = [ident for el in raiz.iter() if el.tag.rsplit('}',1)[-1]=='loc'
               and (ident := conversor(el.text or ''))]
        if not ids:
            raise ValueError(f'Nenhuma entrada encontrada no sitemap de {aba}.')
        with closing(conectar()) as db, db:
            if aba=='filmes':
                db.execute('INSERT OR IGNORE INTO fila(ident,prioridade) VALUES (?,2)',(embedy.PILOTO,))
                total = db.executemany('INSERT OR IGNORE INTO fila(ident) VALUES (?)',
                                       ((ident,) for ident in ids)).rowcount
            else:
                total = _agendar_series(db,ids,0)
            db.execute('INSERT OR IGNORE INTO configuracao VALUES (?,1)',(chave,))
        log(f'Sitemap de {aba}: {len(ids)} títulos | Novos na fila: {total}')


def agendar_serie(pagina):
    ident = embedy.id_episodio(pagina)
    if not ident:
        raise ValueError('Série do EmbedyPlayer inválida.')
    with closing(conectar()) as db, db:
        return _agendar_series(db,[ident],2)


def verificar_playlist(url, referer):
    for _ in range(3):
        playlist = embedy.obter(url, referer, limite=3_000_000)
        linhas = [linha.strip() for linha in playlist.splitlines() if linha.strip()]
        if not linhas or linhas[0] != '#EXTM3U' or any(
                linha.startswith(('#EXT-X-KEY', '#EXT-X-SESSION-KEY')) for linha in linhas):
            raise embedy.SemVideo('HLS inválido ou protegido.')
        enderecos = [urljoin(url, linha) for linha in linhas if not linha.startswith('#')]
        if not enderecos or not all(map(embedy.url_player, enderecos)):
            raise embedy.SemVideo('Segmentos indisponíveis no provedor do Player 6.')
        if not any(linha.startswith('#EXT-X-STREAM-INF') for linha in linhas):
            if '#EXT-X-ENDLIST' not in linhas:
                raise embedy.SemVideo('Transmissão incompleta.')
            return url
        url = enderecos[0]
    raise embedy.SemVideo('Playlist com redirecionamentos demais.')


def validar(ident):
    pagina = f'{embedy.BASE}/embed/{ident}'
    endereco, referer, identidade = embedy.configuracao(pagina)
    if identidade:
        with closing(conectar()) as db:
            if db.execute('SELECT 1 FROM fontes WHERE identidade_video=? AND ident<>?',
                          (identidade, ident)).fetchone():
                raise embedy.SemVideo('Vídeo já indexado.')
    endereco = verificar_playlist(endereco, referer)
    args = ['-rw_timeout', '7000000', '-user_agent', embedy.UA, '-headers', f'Referer: {referer}\r\n']
    try:
        video, audio, _ = redecanais_player.sondar_video(endereco, timeout=15, entrada=args)
    except ValueError as erro:
        raise embedy.SemVideo('A origem não entregou ambas as faixas.') from erro
    teste = subprocess.run(
        ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', *args, '-i', endereco,
         '-map', f"0:{video['index']}", '-map', f"0:{audio['index']}",
         '-t', '2', '-f', 'null', '-'], capture_output=True, timeout=16,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if teste.returncode:
        raise embedy.SemVideo('Áudio ou vídeo não decodificável.')
    tipo = 'serie' if '/' in ident else 'filme'
    dados = embedy.ler_pagina(f'{embedy.BASE}/assistir/{tipo}/{ident}')
    nome = ' '.join(dados.h1.split()) or dados.metadados.get('og:title', '')
    nome = re.sub(r'^Assistir\s+', '', nome, flags=re.I)
    nome = re.sub(r'\s*\[S\d+E\d+\]\s*$', '', nome, flags=re.I)
    nome = re.sub(r'\s+-\s+((?:19|20)\d{2})$', r' (\1)', nome)
    if ident == embedy.PILOTO:
        nome = 'Pânico (1996)'
    if not nome:
        raise embedy.SemVideo('Página sem título.')
    imagem = dados.metadados.get('og:image', '')
    img = urlsplit(imagem)
    if img.scheme != 'https' or img.netloc != 'image.tmdb.org':
        imagem = ''
    return nome, imagem, identidade or None


def processar_um(preferir_series=False):
    agora = time.time()
    with closing(conectar()) as db, db:
        row = db.execute('''
            UPDATE fila SET proxima=?
            WHERE rowid=(SELECT rowid FROM fila WHERE estado='pendente' AND proxima<=?
                         ORDER BY prioridade DESC, ((instr(ident,'/')>0) = ?) DESC, rowid LIMIT 1)
            RETURNING ident,tentativas,prioridade
        ''', (agora+180,agora,preferir_series)).fetchone()
    if not row:
        return False
    ident,tentativas,prioridade = row
    descoberta = ident.startswith('serie:')
    caminho = ident.removeprefix('serie:')
    serie = '/' in caminho
    tipo = 'serie' if serie else 'filme'
    url = f'{embedy.BASE}/assistir/{tipo}/{caminho}'
    nome = imagem = identidade = None
    espera = 0
    try:
        if descoberta:
            episodios = embedy.episodios_disponiveis(caminho)
            with closing(conectar()) as db, db:
                novos = db.executemany('INSERT OR IGNORE INTO fila (ident,prioridade) VALUES (?,?)',
                                       ((ep,min(1,prioridade)) for ep in episodios)).rowcount
            estado = 'mapeado'
            resultado = f'Episódios encontrados: {len(episodios)} | Novos na fila: {novos}'
        else:
            nome, imagem, identidade = validar(caminho)
            estado = 'indexado'
            resultado = 'Episódios adicionados: 1' if serie else 'Filmes adicionados: 1'
    except embedy.SemVideo as erro:
        estado, resultado = 'ignorado', f'Ignorado: {erro}'
    except (subprocess.SubprocessError, OSError, ValueError) as erro:
        tentativas += 1
        estado = 'pendente' if tentativas < 4 else 'erro'
        espera = time.time()+60*2**(tentativas-1) if estado == 'pendente' else 0
        detalhe = f'HTTP {erro.code}' if isinstance(erro, urllib.error.HTTPError) else type(erro).__name__
        resultado = f'{estado.capitalize()} após tentativa {tentativas}/4 ({detalhe}).'
    with closing(conectar()) as db, db:
        if estado == 'indexado':
            item = embedy._item(ident,nome,imagem)
            gravado = db.execute('INSERT OR IGNORE INTO fontes VALUES (?,?,?,?,?,?)',
                                 (ident,nome,imagem,identidade,item['id'],item['hash'])).rowcount
            if not gravado:
                estado, resultado = 'ignorado', 'Ignorado: vídeo já indexado.'
        db.execute('UPDATE fila SET estado=?,tentativas=?,proxima=? WHERE ident=?',
                   (estado,tentativas,espera,ident))
    log(f'Página: {url}\n{resultado}\n')
    return True


def estado():
    if not embedy.DB.is_file():
        return {'estado':'aguardando_importacao','mensagem':'Aguardando importação inicial'}
    with closing(sqlite3.connect(embedy.DB.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        dados = dict(db.execute('SELECT estado,count(*) FROM fila GROUP BY estado'))
        iniciou = db.execute("SELECT count(*) FROM configuracao WHERE chave IN ('sitemap_importado','sitemap_series_importado')").fetchone()[0]==2
        filmes,episodios,series = db.execute('''
            SELECT count(CASE WHEN instr(ident,'/')=0 THEN 1 END),
                   count(CASE WHEN instr(ident,'/')>0 THEN 1 END),
                   count(DISTINCT CASE WHEN instr(ident,'/')>0
                       THEN substr(ident,1,instr(ident,'/')-1) END)
            FROM fontes
        ''').fetchone()
    p = dados.get('pendente',0)
    mensagem = f'{filmes} filmes · {series} séries ({episodios} episódios) liberados · {p} páginas na fila'
    if dados.get('erro'):
        mensagem += f" · {dados['erro']} falhas"
    return {'estado':'importando' if p else 'concluido' if iniciou else 'aguardando_importacao',
            'mensagem':mensagem, 'indexados':filmes+episodios, 'filmes':filmes, 'series':series,
            'episodios':episodios, 'pendentes':p, 'ignorados':dados.get('ignorado',0)}


def bloquear_fila(pausa):
    # A versão já em execução também respeita a trava na hora de reservar uma página.
    with closing(conectar()) as db, db:
        db.execute('''
            CREATE TRIGGER IF NOT EXISTS embedy_pausa_fila
            BEFORE UPDATE OF proxima ON fila
            WHEN OLD.estado='pendente' AND NEW.estado='pendente'
              AND NEW.tentativas=OLD.tentativas AND NEW.prioridade=OLD.prioridade
              AND NEW.proxima>OLD.proxima
              AND EXISTS (SELECT 1 FROM configuracao WHERE chave='fila_pausada' AND valor=1)
            BEGIN SELECT RAISE(IGNORE); END
        ''')
        db.execute("INSERT OR REPLACE INTO configuracao VALUES ('fila_pausada',?)", (int(pausa),))


def solicitar():
    with closing(conectar()) as db, db:
        db.execute("INSERT OR REPLACE INTO configuracao VALUES ('novidades_solicitadas',1)")


@contextmanager
def executor_exclusivo():
    with LOCK.open('a+b') as arq:
        if not arq.tell():
            arq.write(b'1')
            arq.flush()
        arq.seek(0)
        try:
            import msvcrt
            msvcrt.locking(arq.fileno(),msvcrt.LK_NBLCK,1)
        except ImportError:
            import fcntl
            try:
                fcntl.flock(arq,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:
                yield False
                return
        except OSError:
            yield False
            return
        yield True
        # O fechamento do arquivo libera o bloqueio inclusive em caso de erro.


def _importar(trigger,stop):
    quando = 0
    preferir_series = False
    while importacoes.aguardar("embedy",stop):
        if trigger.is_set():
            trigger.clear()
            solicitar()
        with closing(conectar()) as db, db:
            solicitada = db.execute("DELETE FROM configuracao WHERE chave='novidades_solicitadas'").rowcount
        if solicitada or time.monotonic() >= quando:
            try:
                recentes()
                sitemap()
                quando = time.monotonic()+INTERVALO_NOVIDADES
            except (OSError,ValueError,ET.ParseError,sqlite3.Error) as erro:
                log(f'Falha ao verificar o catálogo ({type(erro).__name__}).')
                quando = time.monotonic()+60
        try:
            tinha = processar_um(preferir_series)
            preferir_series = not preferir_series
        except sqlite3.Error as erro:
            log(f'Falha na fila ({type(erro).__name__}).')
            tinha = False
        trigger.wait(INTERVALO if tinha else min(30,max(1,quando-time.monotonic())))


def rotina(trigger, stop):
    while not stop.is_set():
        try:
            with executor_exclusivo() as livre:
                if livre:
                    _importar(trigger,stop)
                elif trigger.is_set():
                    trigger.clear()
                    solicitar()
        except (OSError,sqlite3.Error) as erro:
            log(f'Falha no importador ({type(erro).__name__}).')
        if not stop.is_set():
            trigger.wait(15)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--status', action='store_true')
    args = parser.parse_args()
    if args.status:
        print(estado()['mensagem'], flush=True)
    else:
        try:
            rotina(threading.Event(),threading.Event())
        except KeyboardInterrupt:
            pass
