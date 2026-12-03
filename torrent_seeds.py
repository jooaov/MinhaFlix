"""Estimativa por tracker UDP para opções de um título, sem iniciar torrents."""
import ipaddress,secrets,socket,struct,threading,time,urllib.parse
from concurrent.futures import ThreadPoolExecutor
LOCK=threading.Lock();CACHE={};PENDING=set();POOL=ThreadPoolExecutor(max_workers=3,thread_name_prefix='seeds')
# Fixed public trackers avoid making arbitrary network requests from catalogue data.
TRACKERS=[('tracker.opentrackr.org',1337),('open.stealth.si',80),('tracker.torrent.eu.org',451),('tracker.openbittorrent.com',80)]

def scrape(host,port,hashes):
 addrs=socket.getaddrinfo(host,port,type=socket.SOCK_DGRAM)
 addr=next((x for x in addrs if ipaddress.ip_address(x[4][0]).is_global),None)
 if not addr:raise OSError('Tracker indisponível')
 family,kind,proto,_,target=addr
 with socket.socket(family,kind,proto) as sock:
  sock.settimeout(3);sock.connect(target);transaction=secrets.randbits(32)
  sock.send(struct.pack('!QII',0x41727101980,0,transaction));reply=sock.recv(4096)
  if len(reply)<16:raise ValueError('Resposta incompleta')
  action,tid,connection=struct.unpack('!IIQ',reply[:16])
  if action!=0 or tid!=transaction:raise ValueError('Resposta inválida')
  transaction=secrets.randbits(32)
  sock.send(struct.pack('!QII',connection,2,transaction)+b''.join(bytes.fromhex(h) for h in hashes));reply=sock.recv(4096)
  if len(reply)<8+12*len(hashes):raise ValueError('Resposta incompleta')
  action,tid=struct.unpack('!II',reply[:8])
  if action!=2 or tid!=transaction:raise ValueError('Resposta inválida')
  return {h:struct.unpack_from('!III',reply,8+12*i)[0] for i,h in enumerate(hashes)}

def worker(items):
 # Compare independent tracker estimates; do not sum overlapping swarms.
 results={h:[] for h,_ in items}
 for host,port in TRACKERS:
  batch=[h for h,allowed in items if (host,port) in allowed][:60]
  if not batch:continue
  try:
   for h,seeds in scrape(host,port,batch).items():results[h].append(seeds)
  except (OSError,ValueError,struct.error):pass
 now=time.monotonic()
 with LOCK:
  for h,values in results.items():
   CACHE[h]={'seeds':max(values) if values else None,'expira':now+(600 if values else 120)};PENDING.discard(h)

def consultar(items):
 now=time.monotonic();todo=[];out={}
 with LOCK:
  for x in items:
   h=x.get('hash','');link=x.get('link','')
   if x.get('direto') or len(h)!=40 or any(c not in '0123456789abcdef' for c in h) or not link.startswith('magnet:'):continue
   entry=CACHE.get(h)
   if entry and entry['expira']>now:
    out[h]={'estado':'pronto' if entry['seeds'] is not None else 'indisponivel','seeds':entry['seeds']};continue
   out[h]={'estado':'consultando','seeds':None}
   if h in PENDING:continue
   present=set()
   for raw in urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get('tr',[]):
    try:
     u=urllib.parse.urlsplit(raw)
     if u.scheme=='udp' and (u.hostname,u.port or 80) in TRACKERS:present.add((u.hostname,u.port or 80))
    except ValueError:pass
   PENDING.add(h);todo.append((h,present))
  if len(CACHE)>20000:
   for k in list(CACHE):
    if CACHE[k]['expira']<=now:CACHE.pop(k,None)
 if todo:
  for i in range(0,len(todo),60):POOL.submit(worker,todo[i:i+60])
 return out
