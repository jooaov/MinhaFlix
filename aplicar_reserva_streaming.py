"""Reinicia o servidor pela bandeja depois que as sessões de vídeo terminarem."""
import ctypes, os, sqlite3, sys, time
from pathlib import Path

ROOT=Path(__file__).resolve().parent
DB=ROOT/'assistir_temporario.sqlite3'
HIST=ROOT/'historico_player.sqlite3'
kernel=ctypes.WinDLL('kernel32',use_last_error=True)
kernel.OpenProcess.argtypes=[ctypes.c_ulong,ctypes.c_int,ctypes.c_ulong]
kernel.OpenProcess.restype=ctypes.c_void_p
kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
kernel.WaitForSingleObject.restype=ctypes.c_ulong
kernel.TerminateProcess.argtypes=[ctypes.c_void_p,ctypes.c_uint]
kernel.CloseHandle.argtypes=[ctypes.c_void_p]

def ocupado():
    try:
        with sqlite3.connect(DB,timeout=10) as c:
            if c.execute('SELECT 1 FROM sessoes WHERE encerrando=0 AND ultimo>? LIMIT 1',(time.time()-150,)).fetchone():return True
        with sqlite3.connect(HIST,timeout=10) as c:
            if c.execute('SELECT 1 FROM historico WHERE atualizado>? LIMIT 1',(time.time()-30,)).fetchone():return True
        return False
    except sqlite3.Error:
        return True

def main():
    pid=int(sys.argv[1]);handle=kernel.OpenProcess(0x00100001,False,pid)
    if not handle:return
    try:
        livre_desde=None
        while kernel.WaitForSingleObject(handle,0)==0x102:
            if ocupado():livre_desde=None
            elif livre_desde is None:livre_desde=time.monotonic()
            elif time.monotonic()-livre_desde>=20:
                if not ocupado():kernel.TerminateProcess(handle,0)
                return
            time.sleep(5)
    finally:kernel.CloseHandle(handle)

if __name__=='__main__':main()
