# Draquinhaflix

Catálogo pessoal para PC, telefone e Roku, com metadados TMDB, importadores, qBittorrent e downloads diretos.

## Dados de catálogo

- `torrents.txt` contém links magnet e torrent exportados do catálogo.
- `dados/progresso_torrents.sqlite3.gz` é um instantâneo do catálogo com links, opções, dados das páginas e progresso de importação. Ele representa o estado na data do commit e não se atualiza sozinho no Git.
- Bancos de trabalho, logs, histórico de reprodução, credenciais, caches e configurações locais são ignorados pelo Git.

Para restaurar o instantâneo em uma instalação nova, com o servidor e os importadores parados e sem substituir um banco que já contenha seus dados, execute no PowerShell dentro da pasta do projeto:

```powershell
python -c "import gzip,shutil; f=gzip.open('dados/progresso_torrents.sqlite3.gz','rb'); o=open('progresso_torrents.sqlite3','xb'); shutil.copyfileobj(f,o); o.close(); f.close()"
```

A opção `xb` impede substituir um banco existente. A cópia pode ser atualizada posteriormente pelos importadores.

## Configuração local

Configure o qBittorrent, as credenciais TMDB e o endereço da rede local antes de iniciar o servidor. Dados sensíveis são mantidos localmente e não acompanham este repositório. O aplicativo Roku precisa de um arquivo local `roku_app/components/config.brs`; `gerar_roku.py` gera esse arquivo e o pacote usando as configurações do computador.

O projeto utiliza Python, FFmpeg e as dependências indicadas pelos imports. A interface do qBittorrent deve estar ativa na porta esperada pela configuração do servidor.

## Iniciar no Windows

No computador configurado, abra o atalho **Draquinhaflix** na área de trabalho para iniciar o servidor e abrir o site. O servidor usa as credenciais locais já configuradas para a interface web do qBittorrent. Se ainda não foram configuradas, execute `abrir_catalogo.bat` para informá-las. O servidor e o computador precisam permanecer ligados enquanto o site ou o app Roku estiverem em uso.

O endereço no Roku é configurado localmente ao gerar o pacote; ajuste `gerar_roku.py` se o IP do servidor mudar. As credenciais do TMDB e do SubDL são armazenadas localmente e não acompanham o repositório.

## FilmeFlix

A importação de filmes e séries pode ser iniciada em segundo plano com `python -u coletar_filmeflix.py`. Ela registra o progresso em `filmeflix_catalogo.sqlite3`, retoma páginas pendentes e não baixa vídeos durante a indexação. Os downloads só começam quando solicitados no catálogo.

No Windows, acompanhe o progresso com:

```powershell
Get-Content D:\torrents\importacao_filmeflix.log -Encoding UTF8 -Wait -Tail 20
```

Após a importação inicial, o servidor verifica periodicamente as seções Lançamentos e Novos Episódios. O banco da importação e os logs são locais e ignorados pelo Git.
