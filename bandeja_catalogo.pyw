import ctypes, os, re, subprocess, sys, threading, time, webbrowser
from pathlib import Path
import pystray
from PIL import Image, ImageDraw

PASTA=Path(__file__).resolve().parent
LOG=PASTA/'catalogo.log'
ERROS=PASTA/'catalogo-erros.log'
CHAVE=PASTA/'chave_catalogo.txt'
CRIAR_SEM_JANELA=0x08000000
mutex=ctypes.windll.kernel32.CreateMutexW(None,False,'Local\\CatalogoTorrentsBandeja')
if ctypes.windll.kernel32.GetLastError()==183:
    sys.exit(0)

if not CHAVE.exists():
    antigo=LOG.read_text(encoding='utf8',errors='replace') if LOG.exists() else ''
    m=re.search(r'chave=([^\s]+)',antigo)
    if m: CHAVE.write_text(m.group(1),encoding='utf8')
if not CHAVE.exists():
    import secrets
    CHAVE.write_text(secrets.token_urlsafe(24),encoding='utf8')
token=CHAVE.read_text(encoding='utf8').strip()
parar=threading.Event()
processo=None

def endereco():
    if not LOG.exists(): return None
    m=re.search(r'http://[^\s]+',LOG.read_text(encoding='utf8',errors='replace'))
    return m.group(0) if m else None

def executar():
    global processo
    env=os.environ.copy(); env['CATALOGO_TOKEN']=token; env['PYTHONUTF8']='1'
    while not parar.is_set():
        with LOG.open('w',encoding='utf8') as saida, ERROS.open('a',encoding='utf8') as erros:
            processo=subprocess.Popen([sys.executable,'-u',str(PASTA/'catalogo_celular.py')],cwd=str(PASTA),env=env,stdout=saida,stderr=erros,stdin=subprocess.DEVNULL,creationflags=CRIAR_SEM_JANELA)
            while processo.poll() is None and not parar.wait(1): pass
            if parar.is_set() and processo.poll() is None:
                processo.terminate(); processo.wait(timeout=10)
        if parar.wait(15): break

def mostrar(icon,item):
    link=endereco()
    ctypes.windll.user32.MessageBoxW(None,link or 'O servidor está iniciando. Tente novamente em alguns segundos.','Endereço do catálogo',0x40)

def abrir(icon,item):
    link=endereco()
    if link: webbrowser.open(link)
    else: mostrar(icon,item)

def sair(icon,item):
    parar.set()
    if processo and processo.poll() is None:
        processo.terminate()
    icon.stop()

imagem=Image.new('RGBA',(64,64),(25,27,35,255)); d=ImageDraw.Draw(imagem)
d.rounded_rectangle((3,3,61,61),radius=13,fill=(205,37,65,255));d.polygon([(25,16),(25,48),(47,32)],fill='white')
menu=pystray.Menu(pystray.MenuItem('Abrir catálogo',abrir,default=True),pystray.MenuItem('Mostrar endereço',mostrar),pystray.MenuItem('Encerrar servidor',sair))
threading.Thread(target=executar,daemon=True).start()
pystray.Icon('CatalogoTorrents',imagem,'Catálogo de torrents',menu).run()
parar.set()
if processo and processo.poll() is None:
    processo.terminate()
