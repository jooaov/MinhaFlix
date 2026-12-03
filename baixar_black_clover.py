import json, pathlib, urllib.request, subprocess, sys, os
BASE='https://api.animefire.one'
DEST=pathlib.Path.home()/'Videos'/'AnimeFire'/'Black Clover'
INDEX=pathlib.Path(__file__).with_name('black_clover_animefire.json')
HEADERS={'User-Agent':'Mozilla/5.0','Referer':'https://animefire.one/','Origin':'https://animefire.one'}
def get(path):
    req=urllib.request.Request(BASE+path+'?v=3',headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r: return json.load(r)['data']
def atualizar():
    dados=get('/anime/lz78h__iYFA')
    index={'titulo':dados['hero']['titles']['BR'],'origem':'https://animefire.one/anime/lz78h__iYFA','episodios':dados['episodes']}
    INDEX.write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Indexados:',len(index['episodios']),'episódios em',INDEX)
    return index
def main():
    if len(sys.argv)==1 or sys.argv[1]=='listar':
        data=atualizar() if not INDEX.exists() else json.loads(INDEX.read_text(encoding='utf-8'))
        for ep in data['episodios']: print(f"T{ep['season']:02} E{ep['number']:03} - {ep.get('title') or ''}")
        print('\nPara baixar: python baixar_black_clover.py baixar TEMPORADA EPISODIO [dublado|legendado]')
        return
    if sys.argv[1]=='atualizar': atualizar(); return
    if sys.argv[1]!='baixar' or len(sys.argv)<4: raise ValueError('Use: baixar TEMPORADA EPISODIO [dublado|legendado]')
    season,number=int(sys.argv[2]),int(sys.argv[3]); audio=sys.argv[4].lower() if len(sys.argv)>4 else 'dublado'
    if audio not in ('dublado','legendado'): raise ValueError('Áudio deve ser dublado ou legendado.')
    data=json.loads(INDEX.read_text(encoding='utf-8')) if INDEX.exists() else atualizar()
    ep=next((x for x in data['episodios'] if x['season']==season and x['number']==number),None)
    if ep is None: raise ValueError('Episódio não encontrado no índice.')
    details=get('/episode/'+ep['id'])
    stream=next((x for x in details['streams'] if x['audio']==audio and x.get('url') and not x.get('is_offline')),None)
    if not stream: raise ValueError('Este áudio não está disponível no momento.')
    DEST.mkdir(parents=True,exist_ok=True)
    output=DEST / f'Black Clover - S{season:02}E{number:03} - {audio}.mp4'
    if output.exists(): raise ValueError('O arquivo já existe: '+str(output))
    print('Baixando para:',output,flush=True)
    result=subprocess.run(['ffmpeg','-nostdin','-n','-allowed_extensions','ALL','-allowed_segment_extensions','ALL','-extension_picky','0','-headers','Referer: https://animefire.one/\r\nOrigin: https://animefire.one\r\n','-user_agent','Mozilla/5.0','-i',stream['url'],'-c','copy','-movflags','+faststart',str(output)])
    if result.returncode: raise RuntimeError('O ffmpeg não concluiu o download; verifique o arquivo parcial.')
    print('Concluído:',output)
if __name__=='__main__':
    try: main()
    except (Exception,KeyboardInterrupt) as e: print('Erro:',e,file=sys.stderr); sys.exit(1)
