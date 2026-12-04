"""Preferência de reserva para streaming experimental."""
import json,os,tempfile,threading
from pathlib import Path
ARQUIVO=Path(__file__).resolve().parent/'reserva_streaming.json'
LOCK=threading.Lock()
MINIMO=30
MAXIMO=300
PADRAO=90

def ler():
 try:
  with ARQUIVO.open(encoding='utf-8') as f:valor=json.load(f).get('segundos')
  return valor if type(valor) is int and MINIMO<=valor<=MAXIMO else PADRAO
 except (OSError,ValueError,AttributeError):return PADRAO

def salvar(valor):
 if type(valor) is not int or not MINIMO<=valor<=MAXIMO:raise ValueError('Informe um valor inteiro entre 30 e 300 segundos.')
 with LOCK:
  fd,tmp=tempfile.mkstemp(prefix='reserva_',suffix='.tmp',dir=ARQUIVO.parent)
  try:
   with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump({'segundos':valor},f)
   os.replace(tmp,ARQUIVO)
  finally:
   if os.path.exists(tmp):os.unlink(tmp)
 return valor
