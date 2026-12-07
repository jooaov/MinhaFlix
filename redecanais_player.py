"""Resolve a opção Abyss do RedeCanais sem persistir URLs temporárias."""
import json
import os
import re
import math
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = 'https://www18.redecanais.in'


def resolver(pagina, post, tipo, numero='4'):
    u = urllib.parse.urlsplit(pagina)
    if (u.scheme != 'https' or u.hostname != 'www18.redecanais.in'
            or not re.fullmatch(r'/(?:filme|episodio)/[^/]+/?', u.path)
            or u.query or u.fragment or not str(post).isdigit()
            or tipo not in ('movie', 'tv') or str(numero) != '4'):
        raise ValueError('Página ou opção RedeCanais inválida.')
    api = f'{BASE}/wp-json/dooplayer/v1/{post}/{tipo}/{numero}'
    req = urllib.request.Request(api, headers={'User-Agent': 'Mozilla/5.0', 'Referer': pagina})
    with urllib.request.urlopen(req, timeout=20) as response:
        dados = json.loads(response.read(65536))
    return resolver_embed(dados.get('embed_url', ''))


def resolver_embed(embed):
    target = urllib.parse.urlsplit(embed)
    if (target.scheme != 'https' or target.hostname != 'embedplay.vip'
            or not re.fullmatch(r'/(?:filme/\d+|serie/\d+/\d+/\d+)/?', target.path)):
        raise ValueError('O servidor BR 4 não informou um player EmbedPlay compatível.')
    from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright
    with sync_playwright() as p:
        chrome = Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Google/Chrome/Application/chrome.exe'
        edge = Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe'
        exe = next((x for x in (chrome, edge) if x.is_file()), None)
        if not exe:
            raise RuntimeError('Chrome ou Edge é necessário para abrir o player.')
        browser = p.chromium.launch(executable_path=str(exe), headless=True)
        try:
            page = browser.new_page()
            page.goto(embed, wait_until='domcontentloaded', timeout=30000)
            opcao = page.get_by_text('Opção 1 (ABYS)', exact=True)
            try:
                opcao.wait_for(state='visible', timeout=12000)
            except PlaywrightTimeout as exc:
                raise ValueError('A opção Abyss não apareceu em 12 segundos.') from exc
            # O evento pertence à linha inteira, que tem uma área de clique
            # mais estável do que o texto durante a abertura do seletor.
            linha = page.locator('.player_select_item').filter(has=opcao)
            alvo = linha if linha.count() == 1 else opcao
            try:
                alvo.click(timeout=10000)
            except PlaywrightTimeout:
                try:
                    alvo.click(timeout=10000)
                except PlaywrightTimeout as exc:
                    raise RuntimeError('A opção Abyss apareceu, mas o clique não foi concluído.') from exc
            fim = time.monotonic() + 20
            while time.monotonic() < fim:
                for frame in page.frames:
                    parsed = urllib.parse.urlsplit(frame.url)
                    if parsed.scheme == 'https' and parsed.hostname == 'embedplayabyss.top' and parsed.path == '/player.html':
                        vid = urllib.parse.parse_qs(parsed.query).get('v', [''])[0]
                        if re.fullmatch(r'[A-Za-z0-9_-]{1,100}', vid):
                            return {'pagina': embed, 'embed': 'https://embedplayabyss.top/player.html?v=' + vid,
                                    'provedor': 'AbyssPlayer'}
                page.wait_for_timeout(250)
            raise RuntimeError('O EmbedPlay não carregou o AbyssPlayer.')
        finally:
            browser.close()


def sondar_video(url, timeout=45, entrada=()):
    probe = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries',
         'stream=index,codec_type,codec_name,pix_fmt,profile,level,channels:'
         'stream_disposition=attached_pic:format=duration', '-of', 'json', *entrada, url],
        capture_output=True, timeout=timeout, check=True,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    info = json.loads(probe.stdout)
    video = next((s for s in info.get('streams', []) if s.get('codec_type') == 'video'
                  and not s.get('disposition', {}).get('attached_pic')), None)
    audio = next((s for s in info.get('streams', []) if s.get('codec_type') == 'audio'), None)
    duracao = float(info.get('format', {}).get('duration') or 0)
    if not video or not audio or not math.isfinite(duracao) or duracao <= 0:
        raise ValueError('O arquivo precisa de vídeo, áudio e duração válidos.')
    return video, audio, duracao


def opcoes_roku(video, audio, hls):
    args = ['-map', f"0:{video['index']}", '-map', f"0:{audio['index']}"]
    compativel = (video.get('codec_name') == 'h264' and video.get('pix_fmt') == 'yuv420p'
                  and video.get('profile') in ('Constrained Baseline', 'Baseline', 'Main', 'High')
                  and 0 < int(video.get('level') or 0) <= 42)
    if compativel:
        args += ['-c:v', 'copy']
    else:
        args += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p',
                 '-vf', "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"]
        if hls:
            args += ['-force_key_frames', 'expr:gte(t,n_forced*6)']
    if audio.get('codec_name') == 'aac' and audio.get('profile') == 'LC' and 0 < (audio.get('channels') or 0) <= 2:
        args += ['-c:a', 'copy']
    else:
        args += ['-c:a', 'aac', '-ac', '2', '-b:a', '160k']
    return args
