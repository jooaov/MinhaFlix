"""Atualiza apenas filmes novos da seção Últimas Atualizações, após a carga inicial."""
import importacoes
import json, re, sqlite3, time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, urlencode
from urllib.robotparser import RobotFileParser
from pathlib import Path
import coletar_torrents as coletor
import deduplicar

PASTA=Path(__file__).resolve().parent
DB=PASTA/'progresso_torrents.sqlite3'
LOG=PASTA/'atualizacoes.log'

def pronto(db):
    try:
        return (db.execute('SELECT COUNT(*) FROM paginas').fetchone()[0] > 0
                and db.execute('SELECT COUNT(*) FROM paginas WHERE concluida=0').fetchone()[0] == 0
                and db.execute('SELECT COUNT(*) FROM mapas').fetchone()[0] > 0
                and db.execute('SELECT COUNT(*) FROM mapas WHERE concluido=0').fetchone()[0] == 0
                and db.execute("SELECT COUNT(*) FROM config WHERE chave IN ('metadados_v1','variantes_v1')").fetchone()[0] == 2)
    except sqlite3.Error: return False

class Novidades(HTMLParser):
    def __init__(self):
        super().__init__(); self.secao=False; self.terminou=False; self.link=None; self.tipo=False; self.texto=''; self.filmes=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); classes=a.get('class','').split()
        if tag=='section' and 'featured-games' in classes and not self.terminou: self.secao=True
        if not self.secao: return
        if tag=='a' and 'lumen-card' in classes:
            self.link=urljoin(coletor.BASE,a.get('href','')); self.texto=''
        if tag=='span' and 'lumen-chip-tipo' in classes and self.link: self.tipo=True
    def handle_data(self,data):
        if self.tipo: self.texto+=data
    def handle_endtag(self,tag):
        if tag=='span' and self.tipo: self.tipo=False
        if tag=='a' and self.link:
            u=urlparse(self.link)
            if self.texto.strip().casefold()=='filme' and u.scheme=='https' and u.netloc==urlparse(coletor.BASE).netloc: self.filmes.append(self.link)
            self.link=None; self.texto=''; self.tipo=False
        if tag=='section' and self.secao: self.secao=False; self.terminou=True

def registrar(texto):
    with LOG.open('a',encoding='utf8') as f: f.write(time.strftime('%Y-%m-%d %H:%M:%S ')+texto+'\n')

def verificar():
    if importacoes.pausada("planeta"):return False
    if not DB.exists(): return False
    with sqlite3.connect(DB, timeout=15) as db:
        if not pronto(db): return False
        robots=RobotFileParser(); robots.parse(coletor.fetch(urljoin(coletor.BASE,'robots.txt')).decode('utf8','replace').splitlines())
        def get(url,data=None):
            if not robots.can_fetch(coletor.AGENT,url): raise RuntimeError('Bloqueado pelo robots.txt: '+url)
            return coletor.fetch(url,data)
        recentes=Novidades(); recentes.feed(get(coletor.BASE).decode('utf8','replace'))
        if not recentes.terminou: raise RuntimeError('Seção Últimas Atualizações não encontrada')
        novos=0
        for url in dict.fromkeys(recentes.filmes):
            if importacoes.pausada("planeta"):break
            if db.execute('SELECT 1 FROM paginas WHERE url=?', (url,)).fetchone(): continue
            p=coletor.Links(); p.feed(get(url).decode('utf8','replace')); opcoes=[]
            for post,group,index,qualidade,formato,tamanho in set(p.buttons):
                payload=urlencode({'action':'lumen_dl_reveal','post_id':post,'group':group,'kind':'download','index':index}).encode()
                result=json.loads(get(urljoin(coletor.BASE,'wp-admin/admin-ajax.php'),payload))
                link=result.get('data',{}).get('url','') if result.get('success') else ''
                if coletor.torrent(link): p.links.add(link); opcoes.append((url,group,index,link,qualidade,formato,tamanho))
                elif not link: raise RuntimeError('Link não disponível para '+url)
            if not p.titulo: raise RuntimeError('Título não encontrado em '+url)
            # A página só é marcada como concluída após recuperar todas as opções.
            db.execute('BEGIN IMMEDIATE')
            p.links = deduplicar.planeta(db,url,p.links)
            opcoes = [opcao for opcao in opcoes if opcao[3] in p.links]
            db.execute('INSERT INTO paginas(url,concluida) VALUES (?,1)',(url,))
            db.execute('INSERT OR REPLACE INTO detalhes VALUES (?,?,?)',(url,re.sub(r'\s+Torrent(?=\s|$)','',p.titulo.strip(),flags=re.I),p.imagem))
            db.executemany('INSERT OR IGNORE INTO links VALUES (?,?)',[(url,link) for link in p.links])
            db.executemany('INSERT INTO opcoes VALUES (?,?,?,?,?,?,?)',opcoes)
            db.commit(); novos+=1
            registrar(f'{p.titulo.strip()} | Fontes adicionadas: {len(p.links)} | {url}')
            coletor.export(db)
        registrar(f'Verificação concluída: {novos} filme(s) novo(s).')
        return True

def rotina(solicitada, encerrada):
    # Enquanto a importação inicial estiver incompleta, nenhum acesso ao site é feito.
    while not encerrada.is_set():
        try:
            if verificar():
                solicitada.clear()
                solicitada.wait(3600)
            else:
                encerrada.wait(60)
        except Exception as exc:
            registrar('Falha na atualização; nova tentativa em uma hora: '+str(exc))
            solicitada.clear(); solicitada.wait(3600)
