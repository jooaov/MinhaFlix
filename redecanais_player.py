"""Resolve a opção Abyss do RedeCanais sem persistir URLs temporárias."""
import json
import os
import re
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
    embed = dados.get('embed_url', '')
    target = urllib.parse.urlsplit(embed)
    if (target.scheme != 'https' or target.hostname != 'embedplay.vip'
            or not re.fullmatch(r'/(?:filme/\d+|serie/\d+/\d+/\d+)/?', target.path)):
        raise ValueError('O servidor BR 4 não informou um player EmbedPlay compatível.')
    from playwright.sync_api import sync_playwright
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
            if not opcao.count():
                raise ValueError('A opção Abyss não está disponível neste título.')
            opcao.click(timeout=10000)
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
