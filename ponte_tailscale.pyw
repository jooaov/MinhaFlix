"""Ponte local para o Tailscale Serve; não escuta na rede doméstica."""
import select,socket,socketserver

class Ponte(socketserver.BaseRequestHandler):
 def handle(self):
  try:
   with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
    s.connect(('192.168.0.1',80));ip=s.getsockname()[0]
   with socket.create_connection((ip,8765),timeout=10) as destino:
    destino.settimeout(None);self.request.settimeout(None)
    sockets=[self.request,destino]
    while True:
     ready,_,_=select.select(sockets,[],[],90)
     if not ready:break
     for origem in ready:
      bloco=origem.recv(262144)
      if not bloco:return
      (destino if origem is self.request else self.request).sendall(bloco)
  except (OSError,ValueError):pass

class Servidor(socketserver.ThreadingTCPServer):
 allow_reuse_address=True
 daemon_threads=True

if __name__=='__main__':
 with Servidor(('127.0.0.1',18765),Ponte) as server:server.serve_forever()
