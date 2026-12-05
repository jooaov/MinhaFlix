"""Libera fontes do RedeCanais depois de comprovar que entregam vídeo."""
import json
import os
import sqlite3
import subprocess
import threading
import time

import abyss_browser
import coletar_redecanais
import redecanais_player


def verificar(url, post, tipo, stop, segunda_tentativa=False):
    ponte = None
    ok, erro = False, ''
    try:
        media = redecanais_player.resolver(url, post, tipo)
        if stop.is_set():
            return False
        ponte = abyss_browser.Ponte(media['pagina'], media['embed'], stop)
        leitura = subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
             '-show_entries', 'stream=codec_type:format=duration', '-of', 'json', ponte.url],
            capture_output=True, timeout=35, check=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        info = json.loads(leitura.stdout)
        ok = bool(info.get('streams')) and float(info['format']['duration']) > 0
        if not ok:
            erro = 'Nenhuma faixa de vídeo encontrada.'
    except Exception as exc:
        erro = str(exc)[:300]
    finally:
        if ponte:
            ponte.close()
    if not stop.is_set():
        with coletar_redecanais.db() as con:
            con.execute('INSERT OR REPLACE INTO rc_video_verificado VALUES (?,?,?,?,?)',
                        (url, post, int(ok), time.time(), erro))
            if segunda_tentativa:
                con.execute('INSERT OR IGNORE INTO rc_video_segunda_tentativa VALUES (?,?)', (url, post))
    return ok


def proxima_fonte():
    with coletar_redecanais.db() as con:
        fonte = con.execute("""
            SELECT f.url,f.post,f.tipo FROM fontes f
            LEFT JOIN rc_video_verificado v ON v.url=f.url AND v.post=f.post
            WHERE f.numero='4' AND v.url IS NULL
            ORDER BY f.rowid LIMIT 1
        """).fetchone()
    if fonte or not coletar_redecanais.pronto():
        return fonte, False
    with coletar_redecanais.db() as con:
        fonte = con.execute("""
            SELECT f.url,f.post,f.tipo,(v.url IS NOT NULL) FROM fontes f
            LEFT JOIN rc_video_verificado v ON v.url=f.url AND v.post=f.post
            LEFT JOIN rc_video_segunda_tentativa r ON r.url=v.url AND r.post=v.post
            WHERE f.numero='4' AND (v.url IS NULL OR (v.ok=0 AND r.url IS NULL))
            ORDER BY (v.url IS NOT NULL),v.atualizado,f.rowid LIMIT 1
        """).fetchone()
    return (fonte[:3], bool(fonte[3])) if fonte else (None, False)


def rotina(stop):
    while not stop.is_set():
        try:
            fonte, segunda_tentativa = proxima_fonte()
            if fonte:
                verificar(*fonte, stop, segunda_tentativa=segunda_tentativa)
            stop.wait(5 if fonte else 60)
        except (OSError, sqlite3.Error) as exc:
            print(f'RedeCanais: falha ao verificar vídeo: {exc}', flush=True)
            stop.wait(60)


if __name__ == '__main__':
    import sys
    from contextlib import closing
    if sys.argv[1:] == ['--monitorar']:
        uri = coletar_redecanais.DB.resolve().as_uri() + '?mode=ro'
        vistos = {}
        try:
            while True:
                with closing(sqlite3.connect(uri, uri=True, timeout=5)) as con:
                    rows = con.execute("""
                        SELECT url,ok,atualizado,erro FROM rc_video_verificado
                        ORDER BY atualizado DESC LIMIT 20
                    """).fetchall()
                for url, ok, atualizado, erro in reversed(rows):
                    if vistos.get(url) == atualizado:
                        continue
                    data = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(atualizado))
                    status = 'Vídeo validado' if ok else 'Vídeo indisponível'
                    print(f'{data} {status}\nPágina: {url}', flush=True)
                    if erro:
                        print(erro, flush=True)
                    vistos[url] = atualizado
                vistos = {url: atualizado for url, _, atualizado, _ in rows}
                time.sleep(5)
        except KeyboardInterrupt:
            pass
        sys.exit(0)
    with coletar_redecanais.db() as con:
        fontes = [con.execute("SELECT url,post,tipo FROM fontes WHERE url=? AND numero='4'", (url,)).fetchone()
                  for url in sys.argv[1:]]
    for fonte in fontes:
        if fonte:
            print(fonte[0], 'OK' if verificar(*fonte, threading.Event()) else 'indisponível', flush=True)
