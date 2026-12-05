"""Optional local TorrServer backend for MinhaFlix (Windows).

No catalogue/importer changes. Use only torrents you are entitled to share.
TorrServer is a dedicated, loopback-only instance; qBittorrent remains independent.
"""
import collections
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing

import player
import organizacao_torrent
import reserva_streaming
from torrent_hls import playlist_inicio

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / 'minhaflix_streaming.json'
TORRSERVER_LOCAL = ROOT / '.torrserver-minhaflix'
LOG = ROOT / 'minhaflix_streaming_metricas.jsonl'
LOCK = threading.RLock()
LOG_LOCK = threading.Lock()
JOBS = {}
READY_LOGGED = collections.OrderedDict()
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
VIDEO_EXT = {'.mp4', '.m4v', '.mov', '.mkv', '.avi', '.webm'}
DEFAULTS = {'engine': 'qbittorrent', 'port': 8091, 'reserve_seconds': 90,
            'adaptive_buffer': False, 'direct_play': False, 'encoder': 'cpu',
            'segment_seconds': 6, 'metadata_timeout': 180, 'probe_timeout': 120,
            'amf_bitrate': '6M'}


def executar_vinculado(cmd, pasta):
    """O Windows encerra o filho quando o servidor perde o handle do job."""
    from ctypes import wintypes as w

    class LimitesBasicos(ctypes.Structure):
        _fields_ = [('ProcessUserTime', ctypes.c_longlong), ('JobUserTime', ctypes.c_longlong),
                    ('Flags', w.DWORD), ('MinWorkingSet', ctypes.c_size_t),
                    ('MaxWorkingSet', ctypes.c_size_t), ('ActiveProcesses', w.DWORD),
                    ('Affinity', ctypes.c_size_t), ('Priority', w.DWORD), ('Scheduling', w.DWORD)]

    class LimitesEstendidos(ctypes.Structure):
        _fields_ = [('Basicos', LimitesBasicos), ('IoCounters', ctypes.c_ulonglong * 6),
                    ('ProcessMemory', ctypes.c_size_t), ('JobMemory', ctypes.c_size_t),
                    ('PeakProcessMemory', ctypes.c_size_t), ('PeakJobMemory', ctypes.c_size_t)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    proc = None
    try:
        limites = LimitesEstendidos()
        limites.Basicos.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limites), ctypes.sizeof(limites)):
            raise ctypes.WinError(ctypes.get_last_error())
        proc = subprocess.Popen(cmd, cwd=pasta, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=FLAGS)
        if not kernel.AssignProcessToJobObject(handle, int(proc._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
    except BaseException:
        kernel.CloseHandle(handle)
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        raise
    return proc, lambda: kernel.CloseHandle(handle)


def iniciar_local():
    if os.name != 'nt':
        return None
    cfg = settings()
    if cfg['engine'] != 'torrserver':
        return None
    porta = cfg['port']
    try:
        if isinstance(api(porta, 'list', timeout=1), list):
            return None  # A instância já aberta tem outro responsável pelo encerramento.
    except (OSError, ValueError):
        pass
    exe = TORRSERVER_LOCAL / 'TorrServer.exe'
    if not exe.is_file():
        raise FileNotFoundError(f'Executável do TorrServer ausente em {exe}')
    dados = TORRSERVER_LOCAL / 'data'
    dados.mkdir(exist_ok=True)
    proc, encerrar = executar_vinculado([str(exe), '--ip', '127.0.0.1', '--port', str(porta),
                                          '--path', str(dados), '--logpath', str(dados / 'torrserver.log')],
                                         TORRSERVER_LOCAL)
    try:
        ate = time.monotonic() + 8
        while proc.poll() is None and time.monotonic() < ate:
            try:
                if isinstance(api(porta, 'list', timeout=1), list):
                    return encerrar
            except (OSError, ValueError):
                time.sleep(.25)
        raise RuntimeError(f'TorrServer não respondeu na porta local {porta}.')
    except BaseException:
        encerrar()
        raise


def settings():
    cfg = DEFAULTS.copy()
    if CONFIG.is_file():
        with CONFIG.open(encoding='utf-8-sig') as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError('minhaflix_streaming.json deve conter um objeto JSON.')
        cfg.update(raw)
    if reserva_streaming.ARQUIVO.is_file():
        cfg['reserve_seconds'] = reserva_streaming.ler()
        cfg['adaptive_buffer'] = False
    if cfg['engine'] not in ('qbittorrent', 'torrserver'):
        raise ValueError('engine deve ser qbittorrent ou torrserver.')
    if cfg['encoder'] not in ('cpu', 'amf'):
        raise ValueError('encoder deve ser cpu ou amf.')
    for key, low, high in [('port', 1024, 65535), ('reserve_seconds', 30, 300),
                           ('segment_seconds', 2, 10), ('metadata_timeout', 30, 600),
                           ('probe_timeout', 30, 600)]:
        if type(cfg[key]) is not int or not low <= cfg[key] <= high:
            raise ValueError(f'Configuração inválida: {key} ({low}-{high}).')
    for key in ('adaptive_buffer', 'direct_play'):
        if type(cfg[key]) is not bool:
            raise ValueError(f'{key} deve ser true ou false.')
    if not re.fullmatch(r'[1-9][0-9]{0,2}M', str(cfg['amf_bitrate'])):
        raise ValueError('amf_bitrate inválido; exemplo: 6M.')
    return cfg


def event(s, name, **fields):
    row = {'utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
           'session': s.get('id', ''), 'event': name,
           'engine': s.get('engine', 'qbittorrent'),
           'elapsed_s': round(max(0, time.time() - s.get('criado', time.time())), 3)}
    row.update(fields)
    try:
        with LOG_LOCK, LOG.open('a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass


def ready_once(s, **fields):
    with LOCK:
        if s['id'] in READY_LOGGED:
            return
        READY_LOGGED[s['id']] = True
        while len(READY_LOGGED) > 2000:
            READY_LOGGED.popitem(last=False)
    event(s, 'ready', **fields)


def api(port, action, timeout=8, **fields):
    body = json.dumps(dict(action=action, **fields)).encode('utf-8')
    request = urllib.request.Request(f'http://127.0.0.1:{port}/torrents', data=body,
                                      headers={'Content-Type': 'application/json'}, method='POST')
    with OPENER.open(request, timeout=timeout) as response:
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError('Resposta TorrServer grande demais.')
    return json.loads(raw) if raw.strip() else None


def magnet_matches(link, h):
    if not isinstance(link, str) or not link.lower().startswith('magnet:?'):
        return False
    vals = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get('xt', [])
    # Restrict the first trial to unambiguous v1 magnets. The existing engine
    # handles other types; never remove a hash different from the expected one.
    hashes = [x[9:].lower() for x in vals if x.lower().startswith('urn:btih:')]
    return len(hashes) == 1 and hashes[0] == h and bool(re.fullmatch('[0-9a-f]{40}', h))


def begin(s, folder, link, persist):
    """Return False only BEFORE making any change to TorrServer (safe fallback)."""
    if not s.get('experimental'):
        return False
    cfg = settings()
    h = s['original']
    if cfg['engine'] != 'torrserver' or not magnet_matches(link, h):
        return False
    port = cfg['port']
    try:
        active = api(port, 'list', timeout=3)
        if not isinstance(active, list):
            raise ValueError('API inesperada.')
    except (OSError, ValueError):
        event(s, 'fallback', reason='torrserver_unavailable')
        return False
    if any(str(t.get('hash', '')).lower() == h for t in active if isinstance(t, dict)):
        raise RuntimeError('Este torrent já existe no TorrServer de teste. Encerre a sessão anterior; não será criado um download duplicado.')
    # Record intended ownership before the add, so a failed HTTP response can be
    # cleaned up after a restart. Use this port exclusively for MinhaFlix.
    s.update(engine='torrserver', ts_hash=h, ts_port=port, ts_owned=True)
    persist(s)
    event(s, 'engine_selected')
    added = api(port, 'add', timeout=30, link=link, title=s['item']['nome'], save_to_db=False)
    if not isinstance(added, dict) or str(added.get('hash', '')).lower() != h:
        raise RuntimeError('TorrServer retornou um identificador inesperado. Sessão interrompida.')
    job = {'session': dict(s), 'cfg': cfg, 'folder': folder / 'ts_hls', 'stop': threading.Event(),
           'proc': None, 'mode': 'hls', 'ready': False, 'error': '', 'done': False,
           'seconds': 0.0, 'target': cfg['reserve_seconds'], 'position': 0.0,
           'status': added, 'file': None, 'video': None, 'readers': set(),
           'samples': collections.deque(maxlen=15)}
    with LOCK:
        JOBS[s['id']] = job
        t = threading.Thread(target=worker, args=(job,), daemon=True, name='minhaflix-torrserver')
        job['thread'] = t
        t.start()
    return True


def update(job, **fields):
    with LOCK:
        job.update(fields)


def history(vid):
    with closing(player.db()) as db:
        r = db.execute('SELECT posicao,duracao,atualizado FROM historico WHERE id=?', (vid,)).fetchone()
    return {'posicao': r[0], 'duracao': r[1], 'atualizado': r[2]} if r else None


def stream_url(job):
    s, f = job['session'], job['file']
    # Only the hash and file ID returned by the trusted local API are used.
    name = urllib.parse.quote(PureWindowsPath(f['path']).name, safe='')
    q = urllib.parse.urlencode({'link': s['ts_hash'], 'index': f['id'], 'play': ''})
    return f"http://127.0.0.1:{s['ts_port']}/stream/{name}?{q}"


def choose_file(st, item=None, episodio=None):
    files = []
    for f in st.get('file_stats') or []:
        if not isinstance(f, dict):
            continue
        path, index, length = f.get('path'), f.get('id'), f.get('length')
        if (isinstance(path, str) and type(index) is int and index > 0 and
                type(length) is int and length > 0 and PureWindowsPath(path).suffix.lower() in VIDEO_EXT):
            files.append({'path': path, 'id': index, 'length': length})
    if len(files)>1 and (item or {}).get('tipo')=='movie':
        return max(files,key=lambda f:f['length'])
    if len(files)>1:
        identificados=[(organizacao_torrent.episodio_arquivo(f['path'],item or {}),f) for f in files]
        identificados=[(ep,f) for ep,f in identificados if ep]
        alvo=tuple(episodio) if episodio else min((ep for ep,f in identificados),default=None)
        matches=[f for ep,f in identificados if ep==alvo]
        if len(matches)!=1:raise ValueError('Não foi possível identificar com segurança o episódio solicitado nos arquivos do torrent.')
        return matches[0]
    if len(files)!=1:raise ValueError('Nenhum vídeo compatível encontrado no torrent.')
    if episodio:
        ep=organizacao_torrent.episodio_arquivo(files[0]['path'],item or {})
        if not ep and organizacao_torrent.pacote(item or {}):raise ValueError('Não foi possível identificar o episódio solicitado no arquivo do torrent.')
        if ep and ep!=tuple(episodio):raise ValueError('O episódio solicitado não foi encontrado neste torrent.')
    return files[0]


def poll_metadata(job):
    s = job['session']
    end = time.monotonic() + job['cfg']['metadata_timeout']
    while not job['stop'].is_set() and time.monotonic() < end:
        st = api(s['ts_port'], 'get', hash=s['ts_hash'])
        if not isinstance(st, dict):
            raise ValueError('Estado inválido do TorrServer.')
        update(job, status=st)
        if st.get('file_stats'):
            return choose_file(st,s['item'],s.get('episodio_alvo'))
        job['stop'].wait(1)
    if not job['stop'].is_set():
        raise TimeoutError('Tempo limite para obter metadados; verifique as fontes.')
    raise InterruptedError()


def terminate(proc):
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass


def probe(job):
    cmd = ['ffprobe', '-v', 'error', '-rw_timeout', '60000000', '-probesize', '8000000',
           '-analyzeduration', '8000000', '-show_streams', '-show_format', '-of', 'json', stream_url(job)]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=FLAGS)
    update(job, proc=p)
    end = time.monotonic() + job['cfg']['probe_timeout']
    try:
        while not job['stop'].is_set():
            try:
                out, err = p.communicate(timeout=.5)
                if p.returncode != 0:
                    raise RuntimeError('FFprobe não conseguiu abrir o vídeo.')
                return json.loads(out)
            except subprocess.TimeoutExpired:
                if time.monotonic() >= end:
                    raise TimeoutError('Tempo limite do FFprobe; metadados do vídeo indisponíveis.')
        raise InterruptedError()
    finally:
        terminate(p)
        update(job, proc=None)


def select_streams(meta, item):
    streams = meta.get('streams') or []
    video = next((x for x in streams if x.get('codec_type') == 'video' and
                  not x.get('disposition', {}).get('attached_pic')), None)
    if video is None:
        raise ValueError('O arquivo não contém vídeo reconhecido pelo FFprobe.')
    audios = [x for x in streams if x.get('codec_type') == 'audio']
    legendado = 'legend' in item.get('idioma', '').lower()
    def pt(x):
        return x.get('tags', {}).get('language', '').lower() in ('por', 'pt', 'pt-br')
    if legendado:
        audio = next((x for x in audios if x.get('tags', {}).get('language') and not pt(x)), None)
    else:
        audio = next((x for x in audios if pt(x)), None)
    audio = audio or next((x for x in audios if x.get('disposition', {}).get('default')), None) or (audios[0] if audios else None)
    return video, audio, audios


def can_direct(job, video, audio, audios):
    # Very conservative and opt-in: H.264 8-bit MP4, one AAC audio track at most.
    # Codec compatibility still depends on profile/level/device; HLS is default.
    return (job['cfg']['direct_play'] and PureWindowsPath(job['file']['path']).suffix.lower() in ('.mp4', '.m4v')
            and video.get('codec_name') == 'h264' and video.get('pix_fmt') == 'yuv420p'
            and video.get('profile') in ('Baseline', 'Constrained Baseline', 'Main', 'High')
            and isinstance(video.get('level'), int) and 0 < video['level'] <= 42
            and len(audios) <= 1 and (audio is None or (audio.get('codec_name') == 'aac' and audio.get('channels', 0) <= 2)))


def hls_info(path):
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
        seconds = sum(float(x.split(':', 1)[1].split(',')[0]) for x in lines if x.startswith('#EXTINF:'))
        if not math.isfinite(seconds) or seconds < 0:
            return 0.0, False
        return seconds, '#EXT-X-ENDLIST' in lines
    except (OSError, ValueError):
        return 0.0, False


def reserve_target(cfg, samples):
    base = cfg['reserve_seconds']
    if not cfg['adaptive_buffer'] or len(samples) < 5:
        return base
    # Observed end-to-end HLS production speed, not raw torrent download rate.
    # Only reduce the reserve after a sustained surplus. A flat sample resets
    # confidence; this is deliberately conservative and remains an experiment.
    if samples[-1][0] - samples[0][0] < 10:
        return base
    rates = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(samples, list(samples)[1:]) if b[0] > a[0]]
    if not rates or min(rates) < 1.5:
        return base
    avg = (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0])
    if avg >= 3:
        return max(30, min(base, 45))
    if avg >= 2:
        return max(30, min(base, 60))
    return base


def command(job, video, audio, encoder):
    if video['codec_name'] == 'h264' and video.get('pix_fmt') == 'yuv420p':
        v = ['-c:v', 'copy']
    elif encoder == 'amf':
        v = ['-c:v', 'h264_amf', '-quality', 'speed', '-pix_fmt', 'nv12', '-b:v', job['cfg']['amf_bitrate']]
    else:
        v = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p']
    a = ['-c:a', 'copy'] if audio and audio.get('codec_name') == 'aac' else ['-c:a', 'aac', '-b:a', '160k']
    maps = ['-map', '0:' + str(video['index'])]
    maps += ['-map', '0:' + str(audio['index'])] if audio else ['-an']
    folder = job['folder']
    return ['ffmpeg', '-nostdin', '-y', '-hide_banner', '-loglevel', 'error', '-rw_timeout', '60000000',
            '-probesize', '8000000', '-analyzeduration', '8000000', '-i', stream_url(job), *maps,
            '-sn', '-dn', *v, *a, '-f', 'hls', '-hls_time', str(job['cfg']['segment_seconds']),
            '-hls_list_size', '0', '-hls_playlist_type', 'event', '-hls_flags', 'temp_file+independent_segments',
            '-hls_segment_filename', str(folder / 'segment-%06d.ts'), str(folder / 'playlist.m3u8')]


def mark_ready(job, **fields):
    with LOCK:
        if job['stop'].is_set() or job['ready']:
            return
        job['ready'] = True
    ready_once(job['session'], mode=job['mode'], **fields)


def hls_run(job, video, audio, encoder):
    folder = job['folder']
    folder.mkdir(parents=True, exist_ok=True)
    s = job['session']
    playlist = folder / 'playlist.m3u8'
    last_sample = last_status = 0.0
    first = False
    with (folder / 'ffmpeg.log').open('ab') as err:
        proc = subprocess.Popen(command(job, video, audio, encoder), stdout=subprocess.DEVNULL,
                                stderr=err, creationflags=FLAGS)
        update(job, proc=proc)
        event(s, 'ffmpeg_started', encoder=encoder, input_codec=video.get('codec_name'))
        try:
            while not job['stop'].is_set():
                seconds, complete = hls_info(playlist)
                now = time.monotonic()
                if seconds > 0 and not first:
                    first = True
                    event(s, 'first_segment', prepared_s=round(seconds, 2))
                if now - last_sample >= 2.5:
                    job['samples'].append((now, seconds))
                    last_sample = now
                target = reserve_target(job['cfg'], job['samples'])
                update(job, seconds=seconds, target=target)
                if seconds >= job['position'] + target or (complete and seconds > 0):
                    mark_ready(job, prepared_s=round(seconds, 2), reserve_s=target)
                if proc.poll() is not None:
                    seconds, complete = hls_info(playlist)
                    update(job, seconds=seconds)
                    if proc.returncode != 0 or not complete or seconds <= 0:
                        return False
                    mark_ready(job, prepared_s=round(seconds, 2), reserve_s=target)
                    return True
                if now - last_status >= 5:
                    last_status = now
                    try:
                        st = api(s['ts_port'], 'get', timeout=3, hash=s['ts_hash'])
                        if isinstance(st, dict):
                            update(job, status=st)
                    except (OSError, ValueError):
                        pass
                job['stop'].wait(.5)
            raise InterruptedError()
        finally:
            terminate(proc)
            update(job, proc=None)


def worker(job):
    s = job['session']
    try:
        f = poll_metadata(job)
        update(job, file=f)
        event(s, 'metadata_ready', size_bytes=f['length'])
        # Match the local Windows identity when both engines return the same path.
        rel = str(PureWindowsPath(f['path']))
        vid = hashlib.sha256((s['original'] + '\n' + rel).encode()).hexdigest()
        hist = history(vid)
        item = s['item']
        ep=organizacao_torrent.episodio_arquivo(f['path'],item)
        context = {'id': vid, 'titulo': item.get('nome', ''), 'pagina': item.get('pagina', ''),
                   'fonte': item.get('fonte', ''), 'imagem': item.get('imagem', ''),
                   'episodio': (f'S{ep[0]:02d}E{ep[1]:02d}' if ep else item.get('episodio', '')), 'arquivo': PureWindowsPath(f['path']).name,
                   'hash': s['original'], 'historico': hist if s.get('retomar', True) else None, 'temporario': True, 'streaming': True}
        update(job, video=context, position=max(0, float((context['historico'] or {}).get('posicao', 0))))
        event(s, 'probe_started')
        meta = probe(job)
        video, audio, audios = select_streams(meta, item)
        event(s, 'probe_done', codec=video.get('codec_name'), audio_codec=(audio or {}).get('codec_name'))
        if can_direct(job, video, audio, audios):
            update(job, mode='direct', video=dict(context, hls=False, url='/video/' + vid))
            mark_ready(job)
            return
        url = '/ts-hls/' + s['id'] + '/' + vid + '/playlist.m3u8'
        update(job, video=dict(context, hls=True, url=url))
        encoder = job['cfg']['encoder']
        success = hls_run(job, video, audio, encoder)
        if not success and encoder == 'amf' and not job['ready'] and not job['stop'].is_set():
            # Never replace segments already exposed to a player.
            event(s, 'encoder_fallback', reason='amf_failed_before_ready')
            for p in job['folder'].iterdir():
                if re.fullmatch(r'(playlist\.m3u8|segment-\d{6}\.ts)(\.tmp)?', p.name):
                    p.unlink()
            job['samples'].clear()
            update(job, seconds=0.0)
            success = hls_run(job, video, audio, 'cpu')
        if not success:
            raise RuntimeError('FFmpeg não concluiu o streaming. Consulte o log da sessão antes de fechar e tente CPU/qBittorrent.')
        event(s, 'hls_complete', prepared_s=round(job['seconds'], 2))
    except InterruptedError:
        pass
    except Exception as exc:
        if not job['stop'].is_set():
            update(job, error=str(exc)[:350])
            event(s, 'error', detail=type(exc).__name__ + ': ' + str(exc)[:250])
    finally:
        update(job, done=True)


def status(s):
    with LOCK:
        job = JOBS.get(s['id'])
        if not job or job['stop'].is_set():
            return {'estado': 'erro', 'mensagem': 'Sessão TorrServer encerrada. Inicie novamente.', 'videos': []}
        error, ready, vid = job['error'], job['ready'], job['video']
        seconds, target, pos = job['seconds'], job['target'], job['position']
        st = dict(job['status'])
        mode = job['mode']
        item = s['item']
        atual = organizacao_torrent.episodio_arquivo((job.get('file') or {}).get('path',''),item)
        chaves=sorted(set(ep for f in st.get('file_stats') or [] if (ep:=organizacao_torrent.episodio_arquivo(f.get('path',''),item))))
        seguinte=next((ep for ep in chaves if atual and ep==(atual[0],atual[1]+1)),None)
        anterior=next((ep for ep in chaves if atual and ep==(atual[0],atual[1]-1)),None)
    if error:
        return {'estado': 'erro', 'mensagem': error, 'videos': [], 'engine': 'torrserver'}
    speed = float(st.get('download_speed') or 0) / 1048576
    peers = st.get('connected_seeders') or 0
    msg = (f'TorrServer · {seconds:.0f}/{pos + target:.0f}s HLS · {speed:.1f} MiB/s · {peers} seeds'
           if vid else f'TorrServer · preparando metadados/vídeo · {peers} seeds')
    if ready:
        msg = 'TorrServer · ' + ('reprodução direta' if mode == 'direct' else 'reserva HLS pronta')
    return {'estado': 'pronto' if ready else 'preparando', 'progresso': 1 if ready else min(.99, seconds / max(1, pos + target)),
            'mensagem': msg, 'tempo_restante_segundos': None, 'videos': [dict(vid)] if ready and vid else [],
            'engine': 'torrserver', 'prepared_seconds': seconds, 'reserve_seconds': target,'proximo_episodio':list(seguinte) if seguinte else None,'episodio_anterior':list(anterior) if anterior else None}

def proximo(s,persist,direcao=1):
    if direcao not in (-1,1):raise ValueError('Direção inválida.')
    with LOCK:
        job=JOBS.get(s['id'])
        if not job or job['stop'].is_set() or not job.get('ready'):raise ValueError('Streaming não está pronto.')
        atual=organizacao_torrent.episodio_arquivo((job.get('file') or {}).get('path',''),s['item'])
        proximos=[f for f in job['status'].get('file_stats') or [] if atual and organizacao_torrent.episodio_arquivo(f.get('path',''),s['item'])==(atual[0],atual[1]+direcao)]
        if len(proximos)!=1:raise ValueError('Próximo episódio não identificado com segurança neste torrent.')
        job['stop'].set();proc=job['proc'];readers=list(job['readers'])
    terminate(proc)
    for reader in readers:
        try:reader.close()
        except OSError:pass
    job['thread'].join(timeout=30)
    if job['thread'].is_alive():raise RuntimeError('Aguarde o encerramento do episódio anterior.')
    s['episodio_alvo']=[atual[0],atual[1]+direcao];persist(s)
    novo={'session':dict(s),'cfg':job['cfg'],'folder':job['folder'].parent / ('ts_hls_'+str(time.time_ns())), 'stop':threading.Event(),
          'proc':None,'mode':'hls','ready':False,'error':'','done':False,'seconds':0.0,'target':job['cfg']['reserve_seconds'],
          'position':0.0,'status':job['status'],'file':None,'video':None,'readers':set(),'samples':collections.deque(maxlen=15)}
    with LOCK:
        JOBS[s['id']]=novo
        thread=threading.Thread(target=worker,args=(novo,),daemon=True,name='minhaflix-torrserver')
        novo['thread']=thread;thread.start()


def active_video(vid, direct_only=False):
    with LOCK:
        for job in JOBS.values():
            if (job['ready'] and not job['stop'].is_set() and job['video'] and job['video']['id'] == vid
                    and (not direct_only or job['mode'] == 'direct')):
                return job
    return None


def save_progress(vid, posicao, duracao):
    job = active_video(vid)
    if job is None:
        return False
    p, d = float(posicao), float(duracao)
    if not math.isfinite(p) or not math.isfinite(d) or not 0 <= p <= 7 * 86400 or not 0 <= d <= 7 * 86400 or (d and p > d + 5):
        raise ValueError('Posição inválida')
    v = job['video']
    with closing(player.db()) as db:
        db.execute('INSERT OR REPLACE INTO historico VALUES (?,?,?,?)', (vid, p, d, time.time()))
        db.execute('INSERT OR REPLACE INTO historico_contexto VALUES (?,?,?,?,?,?,?,?)',
                   (vid, v['titulo'], v['pagina'], v['fonte'], v['imagem'], v['episodio'], v['arquivo'], v['hash']))
        db.commit()
    return True


def serving_event(job):
    with LOCK:
        if job.get('served'):
            return
        job['served'] = True
    event(job['session'], 'first_media_request', mode=job['mode'])


def serve_hls(handler, path, inicio=0):
    m = re.fullmatch(r'/ts-hls/([0-9a-f]{32})/([0-9a-f]{64})/(playlist\.m3u8|segment-\d{6}\.ts)', path)
    if not m:
        return handler.reply(404, 'Não encontrado')
    sid, vid, name = m.groups()
    with LOCK:
        job = JOBS.get(sid)
        allowed = job and job['mode'] == 'hls' and job['ready'] and not job['stop'].is_set() and job['video']['id'] == vid
    if not allowed:
        return handler.reply(404, 'Sessão não disponível')
    file = job['folder'] / name
    try:
        if name.endswith('.m3u8'):
            return handler.reply(200, playlist_inicio(file.read_bytes(),inicio).decode('utf-8'),
                                 'application/vnd.apple.mpegurl')
        with file.open('rb') as f:
            size = os.fstat(f.fileno()).st_size
            if name.endswith('.ts'):
                serving_event(job)
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/vnd.apple.mpegurl' if name.endswith('.m3u8') else 'video/mp2t')
            handler.send_header('Content-Length', str(size))
            handler.send_header('Cache-Control', 'no-store')
            handler.end_headers()
            shutil.copyfileobj(f, handler.wfile, length=256 * 1024)
    except FileNotFoundError:
        handler.reply(404, 'Trecho não disponível')
    except OSError:
        handler.close_connection = True


def serve_direct(handler, vid):
    job = active_video(vid, direct_only=True)
    if job is None:
        return False
    headers = {}
    rng = handler.headers.get('Range')
    if rng:
        if not re.fullmatch(r'bytes=(?:\d+-\d*|-\d+)', rng):
            handler.reply(416, 'Intervalo inválido')
            return True
        headers['Range'] = rng
    req = urllib.request.Request(stream_url(job), headers=headers)
    response = None
    sent = False
    try:
        response = OPENER.open(req, timeout=65)
        with LOCK:
            if job['stop'].is_set():
                handler.reply(404, 'Sessão encerrada')
                return True
            job['readers'].add(response)
        serving_event(job)
        handler.send_response(response.status)
        handler.send_header('Content-Type', 'video/mp4')
        for name in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
            if response.headers.get(name):
                handler.send_header(name, response.headers[name])
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        sent = True
        while not job['stop'].is_set():
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            handler.wfile.write(chunk)
    except urllib.error.HTTPError as exc:
        if not sent:
            handler.reply(416 if exc.code == 416 else 503, 'Trecho ainda indisponível')
        exc.close()
    except (OSError, ValueError):
        if not sent:
            try:
                handler.reply(503, 'TorrServer indisponível')
            except OSError:
                pass
        handler.close_connection = True
    finally:
        if response is not None:
            with LOCK:
                job['readers'].discard(response)
            response.close()
    return True


def close_session(s):
    with LOCK:
        job = JOBS.get(s['id'])
        if job:
            job['stop'].set()
            proc = job['proc']
            readers = list(job['readers'])
        else:
            proc, readers = None, []
    terminate(proc)
    # Remove only a torrent registered by this session, on the dedicated port.
    if s.get('ts_owned'):
        h = s.get('ts_hash', '')
        port = s.get('ts_port')
        if not re.fullmatch('[0-9a-f]{40}', h) or h != s.get('original') or type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError('Identidade TorrServer inválida; cache preservado.')
        api(port, 'rem', hash=h)
    # Removing the torrent also releases blocked reads. Never delete the HLS
    # directory while its worker may still write to it.
    for reader in readers:
        try:
            reader.close()
        except OSError:
            pass
    if job:
        job['thread'].join(timeout=30)
        if job['thread'].is_alive():
            raise RuntimeError('Worker TorrServer ainda está encerrando; cache preservado.')
    with LOCK:
        JOBS.pop(s['id'], None)
    event(s, 'stop')
