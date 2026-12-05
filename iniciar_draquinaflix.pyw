"""Inicia a Draquinhaflix e abre o site local no navegador padrão."""
import ctypes, os, socket, subprocess, sys, time, urllib.request, webbrowser
from pathlib import Path
ROOT=Path(__file__).resolve().parent
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)

def aviso(texto):
 ctypes.windll.user32.MessageBoxW(None,texto,'Draquinhaflix',0x40)

def endereco():
 with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
  sock.connect(('192.168.0.1',80));return 'http://'+sock.getsockname()[0]+':8765/'

def ativo(url):
 try:
  with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url,timeout=2) as r:return r.status==200 and b'/draquina-gatos.jpg' in r.read(65536)
 except (OSError,ValueError):return False

def iniciar_bandeja():
 executable=Path(sys.executable)
 if executable.name.lower()=='python.exe' and executable.with_name('pythonw.exe').is_file():executable=executable.with_name('pythonw.exe')
 with (ROOT/'catalogo-bandeja.log').open('ab') as log:
  subprocess.Popen([str(executable),'-u',str(ROOT/'bandeja_catalogo.pyw')],cwd=str(ROOT),stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=FLAGS,close_fds=True)

def main():
 try:url=endereco()
 except OSError:aviso('Não foi possível identificar a rede. Conecte o computador à rede e tente novamente.');return
 if ativo(url):iniciar_bandeja();webbrowser.open(url);return
 if not (ROOT/'credenciais.dat').exists():aviso('As credenciais do qBittorrent ainda não estão configuradas. Execute abrir_catalogo.bat uma vez para informá-las.');return
 try:
  import winreg
  with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\qBittorrent') as reg:
   qb=Path(winreg.QueryValueEx(reg,'InstallLocation')[0])/'qbittorrent.exe'
 except (OSError,FileNotFoundError):qb=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'qBittorrent'/'qbittorrent.exe'
 if qb.is_file():
  try:
   with socket.create_connection(('127.0.0.1',8080),timeout=1):pass
  except OSError:subprocess.Popen([str(qb)],cwd=str(qb.parent),creationflags=FLAGS)
 iniciar_bandeja()
 for _ in range(40):
  if ativo(url):webbrowser.open(url);return
  time.sleep(1)
 aviso('O servidor não iniciou. Verifique se o qBittorrent e a interface web na porta 8080 estão ativos. Consulte D:\\torrents\\catalogo-iniciador.log.')

if __name__=='__main__':main()
