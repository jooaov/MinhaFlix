"""Pausa persistente das importações, aplicada entre unidades de trabalho."""
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'controle_importacoes.sqlite3'
FONTES = {
    'planeta': 'Planeta Filmes',
    'baixe': 'BaixeTorrent',
    'anime': 'AnimesTorrents',
    'torrenthd': 'Torrent Filmes HD',
    'animefire': 'AnimeFire',
    'filmeflix': 'FilmeFlix',
    'redecanais': 'RedeCanais',
    'embedy': 'EmbedyPlayer',
    'noveflix': 'NoveFlix (metadados)',
    'pendentes': 'Reimportação de pendentes',
}


def pausadas():
    if not DB.is_file():
        return set()
    with closing(sqlite3.connect(DB, timeout=5)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pausas'").fetchone():
            return set()
        return {fonte for (fonte,) in db.execute('SELECT fonte FROM pausas')}


def pausada(fonte):
    return fonte in pausadas()


def definir(fonte, pausa):
    if fonte not in FONTES or fonte == 'redecanais' or type(pausa) is not bool:
        raise ValueError('Fonte ou estado de importação inválido.')
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS pausas(fonte TEXT PRIMARY KEY)')
        if pausa:
            db.execute('INSERT OR IGNORE INTO pausas VALUES (?)', (fonte,))
        else:
            db.execute('DELETE FROM pausas WHERE fonte=?', (fonte,))


def aguardar(fonte, stop=None):
    while pausada(fonte):
        if stop is None:
            time.sleep(1)
        elif stop.wait(1):
            return False
    return stop is None or not stop.is_set()


@contextmanager
def exclusivo(nome):
    with (ROOT / f'{nome}_importacao.lock').open('a+b') as arq:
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
