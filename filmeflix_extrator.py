"""Identifica players públicos do FilmeFlix e fontes HLS Vidmoly."""
import json,re,urllib.error,urllib.parse,urllib.request
from html.parser import HTMLParser

BASE='https://filmeflix.surf/'
HEADERS={'User-Agent':'Mozilla/5.0'}

class Players(HTMLParser):
 def __init__(self):super().__init__();self.options=[];self.current=None
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='li' and 'dooplay_player_option' in a.get('class','').split() and a.get('data-nume','').isdigit() and a.get('data-post','').isdigit() and a.get('data-type') in ('movie','tv'):
   self.current={'post':a['data-post'],'numero':a['data-nume'],'tipo':a['data-type'],'nome':''}
 def handle_data(self,text):
  if self.current:self.current['nome']+=text
 def handle_endtag(self,tag):
  if tag=='li' and self.current:
   self.current['nome']=' '.join(self.current['nome'].split());self.options.append(self.current);self.current=None

def obter(url,referer=None,data=None,limit=2_000_000):
 h=dict(HEADERS)
 if referer:h['Referer']=referer
 if data is not None:h['X-Requested-With']='XMLHttpRequest'
 with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=h),timeout=20) as r:
  raw=r.read(limit+1)
  if len(raw)>limit:raise ValueError('Resposta excede o limite.')
  return raw

def opcoes(pagina):
 u=urllib.parse.urlsplit(pagina)
 if u.scheme!='https' or u.hostname!='filmeflix.surf' or not re.fullmatch(r'/(?:filmes|episodios)/[^/]+/?',u.path) or u.query:raise ValueError('Página FilmeFlix inválida.')
 parser=Players();parser.feed(obter(pagina).decode('utf8','replace'));return parser.options

def embed_player(pagina,opcao,verificar=True):
 if verificar and opcao not in opcoes(pagina):raise ValueError('Opção de player inválida.')
 payload=urllib.parse.urlencode({'action':'doo_player_ajax','post':opcao['post'],'nume':opcao['numero'],'type':opcao['tipo']}).encode()
 info=json.loads(obter(urllib.parse.urljoin(BASE,'wp-admin/admin-ajax.php'),pagina,payload))
 embed=info.get('embed_url','');u=urllib.parse.urlsplit(embed)
 if u.scheme!='https' or u.hostname not in ('player.abyssplayer.com','vidmoly.org','www.vidmoly.org'):raise ValueError('Este provedor de vídeo ainda não é suportado.')
 return embed

def fonte(pagina,opcao):
 embed=embed_player(pagina,opcao);u=urllib.parse.urlsplit(embed)
 if u.scheme=='https' and u.hostname=='player.abyssplayer.com':
  return {'embed':embed,'provedor':'AbyssPlayer'}
 if u.scheme!='https' or u.hostname not in ('vidmoly.org','www.vidmoly.org'):raise ValueError('Este provedor de vídeo ainda não é suportado.')
 body=obter(embed,pagina).decode('utf8','replace')
 m=re.search(r"file\s*:\s*['\"](https://[^'\"]+\.m3u8[^'\"]*)",body,re.I)
 if not m:raise ValueError('O provedor não retornou uma transmissão HLS.')
 return {'url':m.group(1),'referer':embed,'provedor':'Vidmoly'}
