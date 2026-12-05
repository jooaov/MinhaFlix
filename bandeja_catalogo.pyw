import ctypes, json, os, re, socket, subprocess, sys, threading, time, webbrowser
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
reiniciar_solicitado=threading.Event()
processo=None

class ProcessoExistente:
    def __init__(self,pid):
        self.pid=pid
        self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        self.kernel.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong]
        self.kernel.OpenProcess.restype=ctypes.c_void_p
        self.kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
        self.kernel.WaitForSingleObject.restype=ctypes.c_ulong
        self.kernel.TerminateProcess.argtypes=[ctypes.c_void_p,ctypes.c_uint]
        self.kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        self.handle=self.kernel.OpenProcess(0x00100001,False,pid)
        if not self.handle:raise OSError('Não foi possível acompanhar o servidor existente')
    def poll(self):
        return None if self.kernel.WaitForSingleObject(self.handle,0)==0x102 else 0
    def terminate(self):
        if self.poll() is None:self.kernel.TerminateProcess(self.handle,0)
    def wait(self,timeout=10):
        self.kernel.WaitForSingleObject(self.handle,int(timeout*1000))
    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None

def servidor_existente():
    comando="Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $_.OwningProcess); if ($p.Name -match '^pythonw?\\.exe$' -and $p.CommandLine -match '(^|[\\\\/])catalogo_celular\\.py([\" ]|$)') { $p.ProcessId } }"
    try:
        result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',comando],capture_output=True,text=True,timeout=12,creationflags=CRIAR_SEM_JANELA)
        ids=[line.strip() for line in result.stdout.splitlines() if line.strip().isdigit()]
        if ids:return ProcessoExistente(int(ids[0]))
    except (OSError,subprocess.TimeoutExpired):pass
    return None

def endereco():
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            sock.connect(('192.168.0.1',80));return 'http://'+sock.getsockname()[0]+':8765/'
    except OSError:pass
    if not LOG.exists(): return None
    m=re.search(r'http://[^\s]+',LOG.read_text(encoding='utf8',errors='replace'))
    return m.group(0) if m else None

def executar():
    global processo
    env=os.environ.copy(); env['CATALOGO_TOKEN']=token; env['PYTHONUTF8']='1'
    while not parar.is_set():
        existente=servidor_existente()
        with LOG.open('a' if existente else 'w',encoding='utf8') as saida, ERROS.open('a',encoding='utf8') as erros:
            processo=existente or subprocess.Popen([sys.executable,'-u',str(PASTA/'catalogo_celular.py')],cwd=str(PASTA),env=env,stdout=saida,stderr=erros,stdin=subprocess.DEVNULL,creationflags=CRIAR_SEM_JANELA)
            while processo.poll() is None and not parar.wait(1): pass
            if parar.is_set() and processo.poll() is None:
                processo.terminate(); processo.wait(timeout=10)
        if existente:existente.close()
        if reiniciar_solicitado.is_set():
            reiniciar_solicitado.clear()
            continue
        if parar.wait(15): break

def mostrar(icon,item):
    link=endereco()
    ctypes.windll.user32.MessageBoxW(None,link or 'O servidor está iniciando. Tente novamente em alguns segundos.','Endereço da Draquinhaflix',0x40)

def abrir(icon,item):
    link=endereco()
    if link: webbrowser.open(link)
    else: mostrar(icon,item)

def parar_trabalhos():
    scripts=('atualizar_imdb.py','reimportar_pendentes.py','coletar_torrents.py','coletar_baixetorrent.py','coletar_animestorrents.py','coletar_torrentfilmeshd.py','coletar_filmeflix.py','indexar_filmeflix_players.py','indexar_animefire.py','atualizar_streaming.py')
    comando="[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine | ConvertTo-Json -Compress"
    try:
        res=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',comando],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20,creationflags=CRIAR_SEM_JANELA,check=True)
        dados=json.loads(res.stdout);dados=dados if isinstance(dados,list) else [dados]
        alvos={int(p['ProcessId']) for p in dados if re.fullmatch(r'pythonw?\.exe',p.get('Name') or '',re.I) and any(str(PASTA / nome).casefold() in (p.get('CommandLine') or '').casefold() for nome in scripts)}
        if processo is not None and getattr(processo,'pid',None):alvos.add(processo.pid)
        descendentes=set();mudou=True
        while mudou:
            novos={int(p['ProcessId']) for p in dados if int(p.get('ParentProcessId') or 0) in alvos|descendentes and int(p['ProcessId']) not in alvos|descendentes}
            mudou=bool(novos);descendentes.update(novos)
        for pid in descendentes|alvos:
            if pid==os.getpid() or (processo is not None and pid==getattr(processo,'pid',None)):continue
            try:
                filho=ProcessoExistente(pid);filho.terminate();filho.wait(timeout=10);filho.close()
            except OSError:pass
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        with ERROS.open('a',encoding='utf8') as f:f.write('Falha ao encerrar tarefas em segundo plano: '+str(exc)+'\n')

def sair(icon,item):
    parar.set()
    parar_trabalhos()
    if processo and processo.poll() is None:
        processo.terminate()
    icon.stop()

def reiniciar(icon,item):
    reiniciar_solicitado.set()
    parar_trabalhos()
    if processo and processo.poll() is None:
        processo.terminate()

imagem=Image.new('RGBA',(64,64),(25,27,35,255)); d=ImageDraw.Draw(imagem)
d.rounded_rectangle((3,3,61,61),radius=13,fill=(205,37,65,255));d.polygon([(25,16),(25,48),(47,32)],fill='white')
menu=pystray.Menu(pystray.MenuItem('Abrir Draquinhaflix',abrir,default=True),pystray.MenuItem('Mostrar endereço',mostrar),pystray.MenuItem('Reiniciar servidor',reiniciar),pystray.MenuItem('Encerrar servidor',sair))
threading.Thread(target=executar,daemon=True).start()
pystray.Icon('CatalogoTorrents',imagem,'Draquinhaflix',menu).run()
parar.set()
if processo and processo.poll() is None:
    processo.terminate()
