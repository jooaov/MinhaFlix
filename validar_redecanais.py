"""Libera fontes do RedeCanais depois de comprovar que entregam vídeo."""
import os
import sqlite3
import socket
import urllib.error
import subprocess
import threading
import time

import abyss_browser
import coletar_redecanais
import redecanais_player


def aguardar_redecanais(stop):
    while not stop.is_set():
        with coletar_redecanais.db() as con:
            pausada=coletar_redecanais.importacao_pausada(con)
        if not pausada:
            return True
        stop.wait(1)
    return False


def verificar(url, post, tipo, stop, segunda_tentativa=False):
    ponte = None
    ok, erro, falha_dns = False, '', False
    try:
        media = redecanais_player.resolver(url, post, tipo)
        if stop.is_set():
            return False
        ponte = abyss_browser.Ponte(media['pagina'], media['embed'], stop)
        video, audio, _ = redecanais_player.sondar_video(ponte.url, timeout=35)
        teste = subprocess.run(
            ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', ponte.url,
             '-map', f"0:{video['index']}", '-map', f"0:{audio['index']}",
             '-t', '2', '-f', 'null', '-'],
            capture_output=True, timeout=35,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        ok = teste.returncode == 0
        if not ok:
            erro = 'Falha ao decodificar áudio e vídeo. ' + teste.stderr.decode(errors='replace')[:210]
    except Exception as exc:
        erro = str(exc)[:300]
        falha_dns = (isinstance(exc, urllib.error.URLError)
                     and isinstance(exc.reason, socket.gaierror))
    finally:
        if ponte:
            ponte.close()
    if not stop.is_set():
        with coletar_redecanais.db() as con:
            if falha_dns:
                adiados = con.execute('UPDATE rc_fila_abyss SET proxima=? WHERE url=? AND post=?',
                                       (time.time()+900,url,post))
                if adiados.rowcount:
                    return False
            con.execute('DELETE FROM rc_fila_abyss WHERE url=? AND post=?',(url,post))
            con.execute('''
                INSERT INTO rc_video_verificado VALUES (?,?,?,?,?)
                ON CONFLICT(url) DO UPDATE
                SET post=excluded.post, ok=excluded.ok, atualizado=excluded.atualizado, erro=excluded.erro
                WHERE NOT ? OR rc_video_verificado.ok=0 OR excluded.ok=1 OR rc_video_verificado.post<>excluded.post
            ''', (url, post, int(ok), time.time(), erro, segunda_tentativa))
            if segunda_tentativa:
                con.execute('INSERT OR IGNORE INTO rc_video_segunda_tentativa VALUES (?,?)', (url, post))
    return ok


def enfileirar_abyss():
    with coletar_redecanais.db() as con:
        inseridos = con.execute('''
            INSERT OR IGNORE INTO rc_fila_abyss (url,post)
            SELECT f.url,f.post FROM fontes f JOIN rc_video_verificado v
              ON v.url=f.url AND v.post=f.post
            WHERE f.numero='4' AND v.ok=0
              AND v.erro='A opção Abyss não está disponível neste título.'
        ''').rowcount
        por_tipo = con.execute('''
            SELECT f.tipo,count(*) FROM rc_fila_abyss q
            JOIN fontes f ON f.url=q.url AND f.post=q.post AND f.numero='4'
            GROUP BY f.tipo
        ''').fetchall()
    print(f'Novas fontes na fila: {inseridos}. Pendentes por tipo: {dict(por_tipo)}', flush=True)


def reservar_abyss():
    agora=time.time()
    with coletar_redecanais.db() as con:
        reservada=con.execute('''
            UPDATE rc_fila_abyss SET proxima=?
            WHERE rowid=(
                SELECT q.rowid FROM rc_fila_abyss q
                JOIN fontes f ON f.url=q.url AND f.post=q.post AND f.numero='4'
                WHERE q.proxima<=? ORDER BY q.rowid LIMIT 1
            )
            RETURNING url,post
        ''',(agora+180,agora)).fetchone()
        if reservada:
            return con.execute("SELECT url,post,tipo FROM fontes WHERE url=? AND post=? AND numero='4'",
                               reservada).fetchone()


def processar_fila_abyss():
    stop=threading.Event()
    sem_dns=False
    while aguardar_redecanais(stop):
        with coletar_redecanais.db() as con:
            existe=con.execute('''
                SELECT 1 FROM rc_fila_abyss q
                JOIN fontes f ON f.url=q.url AND f.post=q.post AND f.numero='4'
                LIMIT 1
            ''').fetchone()
        if not existe:
            return
        try:
            socket.getaddrinfo('www18.redecanais.in',443,type=socket.SOCK_STREAM)
        except socket.gaierror:
            if not sem_dns:
                print('O domínio do RedeCanais não resolve no servidor. A fila continua pendente.',flush=True)
            sem_dns=True
            stop.wait(60)
            continue
        sem_dns=False
        fonte=reservar_abyss()
        if fonte:
            ok=verificar(*fonte,stop,segunda_tentativa=True)
            print(f'{"Validado" if ok else "Pendente ou indisponível"}: {fonte[0]}',flush=True)
        stop.wait(5 if fonte else 30)


def proxima_fonte():
    prioridade=reservar_abyss()
    if prioridade:
        return prioridade,True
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
    while aguardar_redecanais(stop):
        try:
            fonte, segunda_tentativa = proxima_fonte()
            if fonte:
                verificar(*fonte, stop, segunda_tentativa=segunda_tentativa)
            stop.wait(5 if fonte else 60)
        except (OSError, sqlite3.Error) as exc:
            print(f'RedeCanais: falha ao verificar vídeo: {exc}', flush=True)
            stop.wait(60)


def priorizar_serie(url):
    serie = coletar_redecanais.normalizar(url)
    if not serie or coletar_redecanais.tipo_url(serie) != 'tv':
        raise ValueError('Informe uma URL de série do RedeCanais.')
    with coletar_redecanais.db() as con:
        serie = coletar_redecanais.existente(con, serie)
    print(f'Prioridade solicitada: {serie}. Aguardando o lote atual.', flush=True)
    fim = threading.Event()
    stop = threading.Event()

    def validar():
        while aguardar_redecanais(stop):
            importacao_finalizada = fim.is_set()
            with coletar_redecanais.db() as con:
                fonte = con.execute("""
                    SELECT f.url,f.post,f.tipo FROM episodios e
                    JOIN fontes f ON f.url=e.url AND f.numero='4'
                    LEFT JOIN rc_video_verificado v ON v.url=f.url AND v.post=f.post
                    WHERE e.serie=? AND v.url IS NULL ORDER BY e.temporada,e.numero LIMIT 1
                """, (serie,)).fetchone()
            if fonte:
                ok = verificar(*fonte, stop)
                print(f'{"Validado" if ok else "Indisponível"}: {fonte[0]}', flush=True)
            elif importacao_finalizada:
                return
            else:
                fim.wait(3)

    worker = threading.Thread(target=validar, daemon=True)
    worker.start()
    try:
        while aguardar_redecanais(stop):
            with coletar_redecanais.lock_importacao() as acquired:
                if acquired:
                    with coletar_redecanais.db() as con:
                        indexada = con.execute('SELECT 1 FROM titulos WHERE url=?', (serie,)).fetchone()
                        if coletar_redecanais.importacao_pausada(con):
                            continue
                        if float(coletar_redecanais.config(con, 'rc_suspenso_ate') or 0) > time.time():
                            raise coletar_redecanais.AcessoSuspenso('Aguarde a janela de nova tentativa do RedeCanais.')
                    if not indexada:
                        coletar_redecanais.indexar(serie, 'tv')
                    while True:
                        with coletar_redecanais.db() as con:
                            if coletar_redecanais.importacao_pausada(con):
                                break
                            ep = con.execute("""
                                SELECT q.url,q.tentativas FROM episodios e JOIN fila q ON q.url=e.url
                                WHERE e.serie=? AND q.estado='pendente' AND q.proxima<=?
                                ORDER BY e.temporada,e.numero LIMIT 1
                            """, (serie, time.time())).fetchone()
                        if not ep:
                            break
                        try:
                            coletar_redecanais.indexar(ep[0], 'episode')
                        except coletar_redecanais.AcessoSuspenso:
                            raise
                        except Exception as exc:
                            coletar_redecanais.falha('fila', ep[0], ep[1], exc)
                    with coletar_redecanais.db() as con:
                        if not coletar_redecanais.importacao_pausada(con):
                            break
            time.sleep(1)
    except (KeyboardInterrupt, coletar_redecanais.AcessoSuspenso):
        stop.set()
        raise
    finally:
        fim.set()
        worker.join()


def revalidar_serie(url):
    serie = coletar_redecanais.normalizar(url)
    if not serie or coletar_redecanais.tipo_url(serie) != 'tv':
        raise ValueError('Informe uma URL de série do RedeCanais.')
    stop = threading.Event()
    tentados = set()
    liberados = 0
    with coletar_redecanais.db() as con:
        serie = coletar_redecanais.existente(con, serie)
    print(f'Revalidação iniciada: {serie}', flush=True)

    while aguardar_redecanais(stop):
        with coletar_redecanais.db() as con:
            falhas = con.execute('''
                SELECT f.url,f.post,f.tipo,e.temporada,e.numero
                FROM episodios e
                JOIN fontes f ON f.url=e.url AND f.numero='4'
                JOIN rc_video_verificado v ON v.url=f.url AND v.post=f.post
                WHERE e.serie=? AND v.ok=0
                ORDER BY e.temporada,e.numero
            ''', (serie,)).fetchall()
        fonte = next((row for row in falhas if row[:2] not in tentados), None)
        if fonte is None:
            break
        pagina, post, tipo, temporada, numero = fonte
        tentados.add((pagina, post))
        print(f'{time.strftime("%Y-%m-%d %H:%M:%S")} T{temporada:02} E{numero:02} | {pagina}', flush=True)
        ok = verificar(pagina, post, tipo, stop, segunda_tentativa=True)
        liberados += int(ok)
        with coletar_redecanais.db() as con:
            erro = con.execute('SELECT erro FROM rc_video_verificado WHERE url=? AND post=?',
                               (pagina, post)).fetchone()
        resultado = 'Vídeo validado' if ok else f'Vídeo indisponível | {erro[0] if erro else "Sem resultado"}'
        print(resultado + '\n', flush=True)
        stop.wait(2)

    print(f'Revalidação concluída. Tentados: {len(tentados)} | Liberados: {liberados}', flush=True)


if __name__ == '__main__':
    import sys
    from contextlib import closing
    if len(sys.argv) == 3 and sys.argv[1] == '--priorizar-serie':
        priorizar_serie(sys.argv[2])
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == '--revalidar-serie':
        revalidar_serie(sys.argv[2])
        sys.exit(0)
    if sys.argv[1:] == ['--enfileirar-abyss']:
        enfileirar_abyss()
        sys.exit(0)
    if sys.argv[1:] == ['--processar-fila-abyss']:
        processar_fila_abyss()
        sys.exit(0)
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
    stop=threading.Event()
    for fonte in fontes:
        if fonte and aguardar_redecanais(stop):
            print(fonte[0], 'OK' if verificar(*fonte, stop) else 'indisponível', flush=True)
