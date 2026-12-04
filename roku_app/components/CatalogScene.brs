sub init()
    m.base = serverBase()
    m.token = serverToken()
    m.list = m.top.findNode("list")
    m.grid = m.top.findNode("grid")
    m.grid.observeField("itemSelected", "gridSelected")
    m.grid.observeField("itemFocused", "gridFocused")
    m.catalogGeneration = 0 : m.firstPage = 0 : m.gridUpdating = false
    m.poster = m.top.findNode("poster")
    m.message = m.top.findNode("message")
    m.video = m.top.findNode("video")
    m.nextButton = m.top.findNode("nextEpisode")
    m.nextButton.observeField("buttonSelected", "nextEpisodeSelected")
    m.nextVideo = invalid : m.nextTask = invalid : m.nextShown = false
    m.fastForwardClock = CreateObject("roTimespan") : m.fastForwardArmed = false
    m.tempProximo = invalid : m.tempAnterior = invalid : m.tempListaVideos = []
    m.anteriorVideo = invalid : m.rewindClock = CreateObject("roTimespan") : m.rewindArmed = false
    m.captionShift = 0
    m.synopsis = m.top.findNode("synopsis")
    m.storage = m.top.findNode("storage")
    m.storageTimer = m.top.findNode("storageTimer")
    m.storageTimer.observeField("fire", "refreshStorage")
    m.storageTimer.control = "start"
    refreshStorage()
    m.tmdbTimer = m.top.findNode("tmdbTimer")
    m.tmdbTimer.observeField("fire", "refreshDetails")
    m.tmdbTimer.control = "start"
    m.downloadTimer = m.top.findNode("downloadTimer")
    m.downloadTimer.observeField("fire", "refreshDownloads")
    m.downloadTimer.control = "start"
    m.seedsTimer = m.top.findNode("seedsTimer")
    m.seedsTimer.observeField("fire", "consultarSeeds")
    m.seedsTask = invalid : m.seedsAttempts = 0
    m.tempTimer = m.top.findNode("tempTimer")
    m.tempTimer.observeField("fire", "pollTemp")
    m.streamingTimer = m.top.findNode("streamingTimer")
    m.streamingTimer.observeField("fire", "refreshStreamingFilter")
    m.tempSession = invalid : m.tempTask = invalid : m.streamingExperimental = false
    m.list.observeField("itemSelected", "selected")
    m.list.observeField("itemFocused", "focused")
    m.video.observeField("state", "videoState")
    m.video.observeField("position", "videoPosition")
    m.video.notificationInterval = 5
    m.actor = "" : m.page = 0 : m.query = "" : m.sort = "nome" : m.genre = "" : m.tipo = "" : m.streaming = "" : m.mode = "menu" : m.lastPosition = 0
    m.continuar = [] : m.continuarCount = 0 : m.favoritosAtivo = false
    loadCatalog()
end sub
sub refreshStorage()
    if m.storageTask <> invalid then return
    m.storageTask = CreateObject("roSGNode", "RequestTask")
    m.storageTask.base = m.base : m.storageTask.token = m.token : m.storageTask.path = "/api/espaco"
    m.storageTask.observeField("result", "storageDone")
    m.storageTask.control = "RUN"
end sub
sub storageDone()
    raw = m.storageTask.result : code = m.storageTask.status : m.storageTask = invalid
    if code <> 200 then m.storage.text = "Espaço indisponível" : return
    d = ParseJson(raw)
    if d = invalid then return
    m.storage.text = "Servidor: " + int(d.servidor.livre / 1073741824).toStr() + " GB | Vídeos: " + int(d.videos.livre / 1073741824).toStr() + " GB livres"
end sub
sub showList(title as string, rows as object)
    m.synopsis.visible = false : m.list.numRows = 9
    m.list.visible = true : m.grid.visible = false : m.poster.visible = true
    m.top.findNode("header").text = title
    m.rows = rows
    content = CreateObject("roSGNode", "ContentNode")
    for each row in rows
        c = content.createChild("ContentNode")
        c.title = row.label
    end for
    m.list.content = content
    m.list.jumpToItem = 0
    m.list.setFocus(true)
    m.poster.uri = ""
    m.message.text = "OK: selecionar | Voltar: anterior"
end sub
sub showGrid(title as string, rows as object, focusIndex = 0 as integer)
    m.synopsis.visible = false
    m.gridUpdating = true
    m.list.visible = false : m.poster.visible = false : m.grid.visible = true
    m.top.findNode("header").text = title
    m.rows = rows
    content = CreateObject("roSGNode", "ContentNode")
    for each row in rows
        c = content.createChild("ContentNode")
        c.title = row.label
        c.shortDescriptionLine1 = row.label
        if type(row.data) = "roAssociativeArray"
            if row.data.fonte <> invalid then c.shortDescriptionLine2 = row.data.fonte
            if row.data.imagem <> invalid and row.data.imagem <> "" then c.HDPosterUrl = row.data.imagem else c.HDPosterUrl = "pkg:/images/placeholder.png"
        else
            c.HDPosterUrl = "pkg:/images/placeholder.png"
        end if
    end for
    m.grid.content = content
    if rows.count() > 0 and focusIndex >= 0 and focusIndex < rows.count() then m.grid.jumpToItem = focusIndex
    m.grid.setFocus(true)
    m.gridUpdating = false
    m.message.text = "OK: abrir detalhes | Desça para mais | *: menu"
end sub
sub gridFocused()
    if m.gridUpdating or m.mode <> "catalog" or not m.grid.visible or m.rows = invalid then return
    if m.hasMore and m.grid.itemFocused >= m.rows.count() - 13 then loadMore()
end sub
sub loadMore()
    if m.pageTask <> invalid or not m.hasMore then return
    m.pageTask = CreateObject("roSGNode", "RequestTask")
    m.pageTask.base = m.base : m.pageTask.token = m.token
    m.pageTask.path = "/api/roku/catalogo?favoritos=" + favoritoParam() + "&pagina=" + (m.page+1).toStr() + "&ordem=" + m.sort + "&genero=" + m.genre + "&tipo=" + m.tipo + "&ator=" + m.actor + "&streaming=" + m.streaming + "&busca=" + m.query
    m.pageTaskGeneration = m.catalogGeneration
    m.pageTask.observeField("result", "moreResponse")
    m.message.text = "Pantufando 🐾"
    m.pageTask.control = "RUN"
end sub
sub moreResponse()
    raw = m.pageTask.result : code = m.pageTask.status : generation = m.pageTaskGeneration
    m.pageTask = invalid
    if generation <> m.catalogGeneration or m.mode <> "catalog" or not m.grid.visible then return
    if code < 200 or code >= 300
        m.message.text = "Não foi possível carregar. Selecione Carregar mais para tentar novamente."
        return
    end if
    d = ParseJson(raw)
    if d = invalid or d.itens = invalid
        m.message.text = "Resposta inválida. Selecione Carregar mais para tentar novamente."
        return
    end if
    foco = m.grid.itemFocused
    rows = []
    for each row in m.rows
        if row.action <> "more" then rows.push(row)
    end for
    m.page = m.page + 1 : m.hasMore = d.mais
    for each x in d.itens
        rows.push({label:x.nome, data:x, page:m.page})
    end for
    if m.hasMore then rows.push({label:"Carregar mais", action:"more"})
    ' Mantém até três lotes; recupera os anteriores pelo primeiro cartão.
    if rows.count() > 122 and foco >= 40
        old = rows
        rows = [{label:"Ver títulos anteriores", action:"older"}]
        start = 40 + m.continuarCount
        m.continuarCount = 0
        if old[0].action = "older" then start = 41
        for j = start to old.count()-1
            rows.push(old[j])
        end for
        foco = foco - start + 1
        m.firstPage = m.firstPage + 1
    end if
    if foco >= rows.count() then foco = rows.count()-1
    if m.favoritosAtivo then showGrid("FAVORITOS", rows, foco) else showGrid("CATÁLOGO", rows, foco)
end sub
sub gridSelected()
    chooseItem(m.grid.itemSelected)
end sub
sub showMenu()
    m.mode = "menu"
    showList("DRAQUINAFLIX", [{label:"Catálogo", action:"catalog"}, {label:"Favoritos", action:"favorites"}, {label:"Continuar assistindo", action:"continueList"}, {label:"Buscar título", action:"search"}, {label:"Ordenar catálogo", action:"sort"}, {label:"Filtrar por tipo", action:"tipo"}, {label:"Filtrar por gênero", action:"genre"}, {label:"Streaming", action:"streamingFilter"}, {label:"Downloads", action:"downloads"}, {label:"Vídeos baixados", action:"library"}, {label:"Atualizar repositório", action:"refresh"}, {label:"Sobre / créditos TMDB", action:"credits"}])
end sub
sub refreshDownloads()
    if m.mode = "downloads" and not m.video.visible and m.task = invalid
        request("/api/roku/downloads", "", "downloadsAuto")
    end if
end sub
sub request(path as string, payload as string, kind as string)
    if m.task <> invalid and m.task.control = "RUN"
        m.message.text = "Aguarde a operação anterior."
        return
    end if
    m.task = CreateObject("roSGNode", "RequestTask")
    m.task.base = m.base : m.task.token = m.token : m.task.path = path : m.task.payload = payload
    m.pending = kind
    m.task.observeField("result", "response")
    if kind <> "downloadsAuto" then m.message.text = "Pantufando 🐾"
    m.task.control = "RUN"
end sub
function enc(s as string) as string
    return s
end function
function favoritoParam() as string
    if m.favoritosAtivo then return "1"
    return "0"
end function
sub loadCatalog()
    m.catalogGeneration = m.catalogGeneration + 1
    m.firstPage = m.page
    m.mode = "catalog"
    request("/api/roku/catalogo?favoritos=" + favoritoParam() + "&pagina=" + m.page.toStr() + "&ordem=" + m.sort + "&genero=" + m.genre + "&tipo=" + m.tipo + "&ator=" + m.actor + "&streaming=" + m.streaming + "&busca=" + m.query, "", "catalog")
end sub
sub refreshStreamingFilter()
    if m.mode = "catalog" and m.streaming <> "" and m.grid.visible and m.task = invalid then m.page = 0 : loadCatalog()
end sub
sub selected()
    chooseItem(m.list.itemSelected)
end sub
sub chooseItem(i as integer)
    if i < 0 or i >= m.rows.count() then return
    r = m.rows[i]
    if m.mode = "menu"
        if r.action = "catalog" then m.favoritosAtivo = false : m.query = "" : m.page = 0 : loadCatalog()
        if r.action = "continueList" then request("/api/continuar", "", "continueList") : return
        if r.action = "favorites" then m.favoritosAtivo = true : m.query = "" : m.genre = "" : m.actor = "" : m.page = 0 : loadCatalog() : return
        if r.action = "search" then searchDialog()
        if r.action = "sort" then showSort()
        if r.action = "tipo" then showTipo()
        if r.action = "genre" then request("/api/roku/generos", "", "genres")
        if r.action = "streamingFilter" then request("/api/roku/streamings", "", "streamings")
        if r.action = "downloads" then request("/api/roku/downloads", "", "downloads")
        if r.action = "library" then request("/api/biblioteca", "", "library")
        if r.action = "refresh" then request("/api/atualizar-repositorio", "{}", "refresh")
        if r.action = "credits" then showCredits()
    else if m.mode = "continueList"
        if r.data <> invalid
            m.item = r.data : m.selectedPage = invalid
            request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
        end if
    else if m.mode = "sorting"
        m.sort = r.action : m.page = 0 : loadCatalog()
    else if m.mode = "genres"
        m.genre = r.action : m.page = 0 : loadCatalog()
    else if m.mode = "tipos"
        m.tipo = r.action : m.page = 0 : loadCatalog()
    else if m.mode = "streamings"
        m.streaming = r.action : m.page = 0 : loadCatalog()
    else if m.mode = "catalog"
        if r.action = "more" then loadMore() : return
        if r.action = "older" then m.page = m.firstPage - 1 : loadCatalog() : return
        m.item = r.data
        m.selectedPage = r.page
        request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
    else if m.mode = "details"
        if r.action = "resume" then m.currentVideo = m.recentVideo : m.startFromZero = false : playVideo() : return
        if r.action = "restart" then m.currentVideo = m.recentVideo : m.startFromZero = true : playVideo() : return
        if r.action = "videos" or r.action = "streamVideos" then showTitleVideos() : return
        if r.action = "versions" then showTitleVersions() : return
        if r.action = "watchTemp" then m.tempOrigin = "details" : m.streamingExperimental = false : showTempVersions() : return
        if r.action = "streamTemp" then m.tempOrigin = "details" : m.streamingExperimental = true : showTempVersions() : return
        if r.action = "resumeTemp" then retomarComModo(m.recentSource,m.recentHistory,"details") : return
        if r.action = "subtitles" then buscarLegendasRoku(false) : return
        if r.action = "seasons" then showSeasonList() : return
        if r.action = "review" then request("/api/revisar-titulo", FormatJson({pagina:m.item.pagina}), "review") : return
        if r.action = "seasonEntry" then m.season = r.data : showSeasonDetail() : return
        if r.action = "episodeEntry" then m.episode = r.data : showEpisodeDetail() : return
    else if m.mode = "subtitleResults"
        if r.data <> invalid then request("/api/legendas/baixar", FormatJson({pagina:m.subtitleContext.pagina,nome:m.subtitleContext.nome,temporada:m.subtitleContext.temporada,episodio:m.subtitleContext.episodio,id:r.data.id}), "subtitleDownloaded")
    else if m.mode = "tempVersions"
        if r.data <> invalid
            m.preparandoFonte = r.data
            m.fallbackTentado = false
            payload={id:r.data.id,experimental:m.streamingExperimental}
            if m.tempOrigin = "episode" and r.data.pacote_episodios = true then payload.episodio_alvo=[m.episode.temporada,m.episode.numero]
            request("/api/assistir/iniciar", FormatJson(payload), "tempStarted")
        end if
    else if m.mode = "resumeMode"
        if r.action = "streaming" or r.action = "assistir" then iniciarRetomada(m.resumeSource,m.resumeHistory,m.resumeOrigin,r.action = "streaming")
    else if m.mode = "tempVideos"
        if r.data <> invalid then m.currentVideo = r.data : showTempPlaybackActions()
    else if m.mode = "tempVideoActions"
        if r.action = "captionPlus" then m.captionShift = m.captionShift + 1 : showTempPlaybackActions() : return
        if r.action = "captionMinus" then m.captionShift = m.captionShift - 1 : showTempPlaybackActions() : return
        m.startFromZero = r.action = "restart" : playVideo()
    else if m.mode = "tempPreparing"
        if r.action = "cancel" then stopTemp() : returnTempOrigin()
    else if m.mode = "titleVersions"
        if r.data = invalid then return
        m.selectedVersion = r.data
        if r.data.download <> invalid
            m.download = r.data.download : showTitleDownloadActions()
        else
            request("/api/baixar", FormatJson({id:r.data.id}), "titleAdded")
        end if
    else if m.mode = "titleDownloadActions"
        if r.action = "excluir" then confirmAction("Excluir este download e seus arquivos do PC?", "deleteTitle") : return
        request("/api/controle", FormatJson({hash:m.download.hash, acao:r.action}), "titleControlled")
    else if m.mode = "titleVideos"
        if r.data = invalid then return
        m.currentVideo = r.data : showTitlePlaybackActions()
    else if m.mode = "titlePlaybackActions"
        if r.action = "captionPlus" then m.captionShift = m.captionShift + 1 : showTitlePlaybackActions() : return
        if r.action = "captionMinus" then m.captionShift = m.captionShift - 1 : showTitlePlaybackActions() : return
        m.startFromZero = r.action = "restart"
        playVideo()
    else if m.mode = "cast"
        return
    else if m.mode = "episodes"
        if r.data <> invalid then m.episode = r.data : showEpisodeDetail()
    else if m.mode = "seasonDetail"
        if r.action = "seasonVersions" then m.seasonVersions = r.data : m.versionsOrigin = "season" : showSeasonVersions() : return
        if r.action = "episodeEntry" then m.episode = r.data : showEpisodeDetail() : return
    else if m.mode = "seasons"
        if r.action = "seasonEntry" then m.season = r.data : showSeasonDetail() : return
    else if m.mode = "seasonVersions"
        if r.data <> invalid then m.selectedVersion = r.data : showSeasonVersionActions()
    else if m.mode = "seasonVersionActions"
        if r.action = "watch" then m.tempOrigin = m.versionsOrigin : m.streamingExperimental = false : request("/api/assistir/iniciar", FormatJson({id:m.selectedVersion.id}), "tempStarted") : return
        if r.action = "stream" then m.tempOrigin = m.versionsOrigin : m.streamingExperimental = true : request("/api/assistir/iniciar", FormatJson({id:m.selectedVersion.id,experimental:true}), "tempStarted") : return
        if r.action = "download" then request("/api/baixar", FormatJson({id:m.selectedVersion.id}), "titleAdded") : return
        if r.action = "manage" then m.download = m.selectedVersion.download : showTitleDownloadActions() : return
    else if m.mode = "episodeDetail"
        if r.action = "epSubtitles" then buscarLegendasRoku(true) : return
        if r.action = "epResume" then m.currentVideo = r.data : m.startFromZero = false : playVideo() : return
        if r.action = "epRestart" then m.currentVideo = r.data : m.startFromZero = true : playVideo() : return
        if r.action = "epVideos" then showEpisodeVideos() : return
        if r.action = "epVersions" then m.seasonVersions = m.episode.versoes : m.versionsOrigin = "episode" : showSeasonVersions() : return
        if r.action = "epTemp" then m.tempOrigin = "episode" : m.streamingExperimental = false : showEpisodeTempVersions() : return
        if r.action = "epExperimental" then m.tempOrigin = "episode" : m.streamingExperimental = true : showEpisodeTempVersions() : return
        if r.action = "epResumeTemp" then retomarComModo(r.data,m.episodeResumeHistory,"episode") : return
        if r.action = "epPlay" and r.data <> invalid then m.currentVideo = r.data : showTitlePlaybackActions() : return
        if r.action = "epWatch" and r.data <> invalid then m.streamingExperimental = false : request("/api/assistir/iniciar", FormatJson({id:r.data.id}), "tempStarted") : return
        if r.action = "epStream" and r.data <> invalid then m.streamingExperimental = true : request("/api/assistir/iniciar", FormatJson({id:r.data.id,experimental:true}), "tempStarted") : return
        if r.action = "epDownload" and r.data <> invalid then request("/api/baixar", FormatJson({id:r.data.id}), "titleAdded") : return
        if r.action = "epManage" and r.data <> invalid then m.download = r.data.download : showTitleDownloadActions() : return
        showDetails()
    else if m.mode = "episodeVideos"
        if r.data <> invalid then m.currentVideo = r.data : showEpisodePlaybackActions()
    else if m.mode = "episodePlaybackActions"
        if r.action = "captionPlus" then m.captionShift = m.captionShift + 1 : showEpisodePlaybackActions() : return
        if r.action = "captionMinus" then m.captionShift = m.captionShift - 1 : showEpisodePlaybackActions() : return
        m.startFromZero = r.action = "restart" : playVideo()
    else if m.mode = "versions"
        if r.action = "review" then request("/api/revisar-titulo", FormatJson({pagina:m.item.pagina}), "review") : return
        request("/api/baixar", FormatJson({id:r.data.id}), "added")
    else if m.mode = "downloads"
        m.download = r.data
        showDownloadActions()
    else if m.mode = "downloadActions"
        if r.action = "files" then request("/api/arquivos", FormatJson({hash:m.download.hash}), "files") : return
        if r.action = "excluir" then confirmAction("Apagar download e arquivos do PC?", "delete") : return
        request("/api/controle", FormatJson({hash:m.download.hash, acao:r.action}), "controlled")
    else if m.mode = "files"
        if r.data.compactado then m.file = r.data : confirmAction("Descompactar " + m.file.nome + "?", "extract")
    else if m.mode = "library"
        m.currentVideo = r.data
        showVideoActions()
    else if m.mode = "videoActions"
        if r.action = "captionPlus" then m.captionShift = m.captionShift + 1 : showVideoActions() : return
        if r.action = "captionMinus" then m.captionShift = m.captionShift - 1 : showVideoActions() : return
        if r.action = "play" then m.startFromZero = false : playVideo()
        if r.action = "convert" then confirmAction("Converter para MP4 e apagar o original? O torrent será pausado.", "convert")
    end if
end sub
sub focused()
    if m.mode = "details"
        if m.metadata <> invalid and m.metadata.imagem <> invalid and m.metadata.imagem <> "" then m.poster.uri = m.metadata.imagem else m.poster.uri = m.item.imagem
        return
    end if
    if m.mode = "credits" then m.poster.uri = "pkg:/images/tmdb.png" : return
    if m.mode = "episodeDetail" then m.poster.uri = m.episode.imagem : return
    i = m.list.itemFocused
    if m.rows <> invalid and i >= 0 and i < m.rows.count()
        r = m.rows[i]
        m.poster.uri = ""
        if type(r.data) = "roAssociativeArray"
            if r.data.imagem <> invalid then m.poster.uri = r.data.imagem
        end if
    end if
end sub
sub response()
    raw = m.task.result : code = m.task.status : kind = m.pending
    m.task = invalid
    if code < 200 or code >= 300
        if kind = "subtitlePlay" then m.playSubtitles = [] : iniciarVideo() : return
        m.message.text = "Erro " + code.toStr() + ": " + raw
        return
    end if
    d = ParseJson(raw)
    rows = []
    if kind = "subtitleResults"
        for each legend in d : rows.push({label:legend.nome,data:legend}) : end for
        if rows.count() = 0 then rows.push({label:"Nenhuma legenda PT-BR encontrada"})
        m.mode = "subtitleResults" : showList("BAIXAR LEGENDA PT-BR", rows)
        return
    else if kind = "subtitleDownloaded"
        m.message.text = "Legenda salva. Use o botão * no player para ativar."
        return
    else if kind = "subtitlePlay"
        m.playSubtitles = d : iniciarVideo() : return
    else if kind = "warm"
        m.message.text = "Servidor conectado. OK: selecionar"
        return
    else if kind = "catalog"
        m.hasMore = d.mais
        m.continuarCount = 0
        for each x in d.itens
            rows.push({label:x.nome, data:x, page:m.page})
        end for
        if m.firstPage > 0 then rows.unshift({label:"Ver títulos anteriores", action:"older"})
        if d.mais then rows.push({label:"Carregar mais", action:"more"})
        m.mode = "catalog"
        if m.favoritosAtivo then showGrid("FAVORITOS", rows) else showGrid("CATÁLOGO", rows)
        if d.streaming_carregando = true
            m.message.text = "Buscando originais no TMDB; resultados parciais."
            if d.total = 0 then m.streamingTimer.control = "start"
        else if d.streaming_erro = true
            m.message.text = "Não foi possível atualizar os originais; tente novamente."
        end if
        if rows.count() = 0 and m.favoritosAtivo then m.message.text = "Nenhum favorito. Adicione títulos pelo site no PC ou telefone."
    else if kind = "continueList"
        for each v in d
            x = {nome:v.titulo,pagina:v.pagina,fonte:v.fonte,imagem:v.imagem}
            rows.push({label:v.titulo + " | " + v.episodio,data:x})
        end for
        if rows.count() = 0 then rows.push({label:"Nenhum título em andamento"})
        m.mode = "continueList" : showGrid("CONTINUAR ASSISTINDO", rows)
    else if kind = "genres"
        rows = [{label:"Todos os gêneros",action:""}]
        for each g in d
            rows.push({label:g.nome,action:g.id})
        end for
        m.mode = "genres" : showList("FILTRAR POR GÊNERO", rows)
    else if kind = "streamings"
        rows = [{label:"Todos os streamings",action:""}]
        for each provider in d : rows.push({label:provider.nome,action:provider.id}) : end for
        m.mode = "streamings" : showList("STREAMING | ORIGINAIS", rows)
    else if kind = "ficha" or kind = "fichaRefresh"
        if kind = "fichaRefresh" and m.mode <> "details" then return
        m.ficha = d : m.metadata = d.metadata
        showDetails()
    else if kind = "tempStarted"
        m.tempSession = d.sessao : m.currentVideo = invalid : m.mode = "tempPreparing"
        titulo = "PREPARANDO PARA ASSISTIR"
        if m.preparandoFonte <> invalid
            titulo = m.preparandoFonte.nome
            if m.preparandoFonte.episodio <> invalid and m.preparandoFonte.episodio <> "" then titulo = titulo + " · " + m.preparandoFonte.episodio
            if m.preparandoFonte.provedor <> invalid and m.preparandoFonte.provedor <> "" then titulo = titulo + " · " + m.preparandoFonte.provedor
        end if
        showList(titulo,[{label:"Cancelar",action:"cancel"}])
        if m.streamingExperimental then m.message.text = "Preparando streaming experimental." else m.message.text = "Baixando temporariamente; a reprodução começa após 100%."
        m.tempTimer.control = "start" : pollTemp()
    else if kind = "tempNextStarted"
        m.mode = "tempPreparing" : showList("PREPARANDO PRÓXIMO EPISÓDIO",[{label:"Cancelar",action:"cancel"}])
        m.tempTimer.control = "start" : pollTemp()
    else if kind = "titleAdded" or kind = "titleControlled"
        request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
    else if kind = "details" or kind = "detailsRefresh"
        if kind = "detailsRefresh" and m.mode <> "details" then return
        m.metadata = d
        showDetails()
    else if kind = "versions"
        for each x in d
            rows.push({label:x.episodio + "  " + x.idioma + "  " + x.qualidade + "  " + x.formato + "  " + x.tamanho, data:x})
        end for
        rows.push({label:"Atualizar este título / novos episódios", action:"review"})
        m.mode = "versions" : showList(m.item.nome + " | Escolha uma versão", rows)
    else if kind = "downloads" or kind = "downloadsAuto"
        if kind = "downloadsAuto" and m.mode <> "downloads" then return
        for each x in d
            pct = int(x.progress * 100)
            rows.push({label:x.nome + " " + x.episodio + "  |  " + pct.toStr() + "%  " + estadoDownload(x), data:x})
        end for
        if kind = "downloadsAuto"
            ' Atualiza os textos sem tirar o foco do controle; reconstrói se a lista mudou.
            same = rows.count() = m.rows.count()
            if same
                for j = 0 to rows.count() - 1
                    if rows[j].data.hash <> m.rows[j].data.hash then same = false : exit for
                end for
            end if
            if same
                for j = 0 to rows.count() - 1
                    m.grid.content.getChild(j).shortDescriptionLine1 = rows[j].label
                end for
                m.rows = rows
            else
                oldFocus = m.grid.itemFocused
                m.mode = "downloads" : showGrid("DOWNLOADS", rows, oldFocus)
            end if
        else
            m.mode = "downloads" : showGrid("DOWNLOADS", rows)
        end if
    else if kind = "library"
        for each x in d
            label = x.titulo + "  |  " + x.episodio + "  " + x.arquivo
            if x.historico <> invalid and x.historico.posicao > 0 then label = "▶ " + label
            rows.push({label:label, data:x})
        end for
        m.mode = "library" : showGrid("VÍDEOS BAIXADOS  |  ▶ = já assistido", rows)
    else if kind = "files"
        for each x in d.arquivos
            label = x.nome
            if x.compactado then label = label + "  |  OK: descompactar"
            rows.push({label:label, data:x})
        end for
        m.mode = "files" : showList("ARQUIVOS", rows)
    else if kind = "refresh"
        request("/api/atualizacao", "", "refreshStatus")
    else if kind = "refreshStatus"
        m.message.text = "Planeta: " + d.planeta.mensagem + " | Baixe: " + d.baixe.mensagem + " | AnimesTorrents: " + d.anime.mensagem + " | AnimeFire: " + d.animefire.mensagem
    else if kind = "review"
        m.message.text = d.mensagem
    else if kind = "added"
        m.message.text = "Enviado ao qBittorrent."
    else if kind = "controlled"
        request("/api/roku/downloads", "", "downloads")
    else if kind = "extract" or kind = "convert"
        m.message.text = "Operação iniciada no PC. Confira o resultado pelo catálogo no celular."
    end if
end sub
sub refreshDetails()
    if m.mode = "details" and m.task = invalid and not m.video.visible
        request("/api/roku/ficha?url=" + m.item.pagina, "", "fichaRefresh")
    end if
end sub
function estadoDownload(t as object) as string
    if t.progress >= 1 and t.extracao <> invalid
        if t.extracao.estado = "em_andamento" then return "Extraindo arquivos"
        if t.extracao.estado = "erro" then return "Erro ao extrair: " + t.extracao.mensagem
    end if
    if t.progress >= 1 then return "Concluído"
    state = LCase(t.state)
    if Instr(1,state,"paused") > 0 or Instr(1,state,"stopped") > 0 then return "Pausado"
    if Instr(1,state,"meta") > 0 then return "Buscando metadados"
    if Instr(1,state,"stalled") > 0 then return "Aguardando fontes"
    if Instr(1,state,"error") > 0 or state = "missingfiles" then return "Erro"
    return "Baixando"
end function
sub showDetails()
    if m.fichaNeedsRefresh = true and m.task = invalid
        m.fichaNeedsRefresh = false
        request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
        return
    end if
    oldFocus = 0
    if m.mode = "details" then oldFocus = m.list.itemFocused
    m.mode = "details" : m.recentVideo = invalid : m.recentSource = invalid : m.recentHistory = invalid : latest = invalid
    if m.ficha.historico <> invalid
        if m.ficha.historico.count() > 0 then latest = m.ficha.historico[0]
    end if
    if m.ficha.videos <> invalid
        for each v in m.ficha.videos
            if latest <> invalid
                if v.id = latest.id then m.recentVideo = v : exit for
            else if m.recentVideo = invalid
                m.recentVideo = v
            end if
        end for
    end if
    m.recentHistory = latest
    if latest <> invalid
        for each v in m.ficha.versoes
            if v.hash = latest.hash and v.hash <> "" then m.recentSource = v : exit for
        end for
    end if
    if latest <> invalid and latest.historico <> invalid and m.recentSource <> invalid
        if latest.historico.modo_reproducao = "streaming" or latest.historico.modo_reproducao = "assistir" then m.recentVideo = invalid
    end if
    rows = []
    if m.recentVideo <> invalid
        if m.recentVideo.historico <> invalid and m.recentVideo.historico.posicao > 0
            rows.push({label:"▶ Continuar: " + m.recentVideo.episodio + " " + m.recentVideo.arquivo,action:"resume"})
        end if
        rows.push({label:"Começar do zero",action:"restart"})
        rows.push({label:"Vídeos e episódios baixados",action:"videos"})
    end if
    if m.recentSource <> invalid and m.recentVideo = invalid then rows.push({label:"▶ Continuar: " + latest.episodio + " " + latest.arquivo,action:"resumeTemp"})
    if m.recentVideo = invalid and m.ficha.videos <> invalid
        if m.ficha.videos.count() > 0 then rows.push({label:"Vídeos e episódios baixados",action:"videos"})
    end if
    rows.push({label:"Downloads e outras fontes",action:"versions"})
    if latest <> invalid
        rows.push({label:"▶ Assistir outra fonte (temporário)",action:"watchTemp"})
    else
        rows.push({label:"▶ Assistir (baixar primeiro)",action:"watchTemp"})
    end if
    rows.push({label:"▶ Streaming do vídeo (experimental)",action:"streamTemp"})
    rows.push({label:"Baixar legenda PT-BR",action:"subtitles"})
    temTemporadas = false
    if m.ficha.temporadas <> invalid then temTemporadas = m.ficha.temporadas.count() > 0
    if m.ficha.episodios_ficha <> invalid then temTemporadas = temTemporadas or m.ficha.episodios_ficha.count() > 0
    if m.metadata <> invalid
        if m.metadata.tipo = "tv" then temTemporadas = true
        if m.metadata.tipo = "movie" then temTemporadas = false
    end if
    if m.ficha.tipo_obra = "movie" then temTemporadas = false
    if temTemporadas then rows.push({label:"Temporadas",action:"seasons"})
    rows.push({label:"Atualizar este título",action:"review"})
    showList(m.item.nome, rows)
    m.list.numRows = 5
    if oldFocus >= 0 and oldFocus < rows.count() then m.list.jumpToItem = oldFocus
    m.poster.uri = m.item.imagem : m.synopsis.visible = true
    status = "Nenhum download adicionado"
    active = 0 : complete = 0 : best = 0
    for each v in m.ficha.versoes
        if v.download <> invalid
            active = active + 1
            if v.download.progress >= 1 then complete = complete + 1
            if v.download.progress > best then best = v.download.progress
        end if
    end for
    if active > 0 then status = active.toStr() + " download(s) | " + complete.toStr() + " concluído(s) | até " + int(best*100).toStr() + "%"
    if active = 1
        for each v in m.ficha.versoes
            if v.download <> invalid then status = estadoDownload(v.download) + " · " + int(v.download.progress*100).toStr() + "%"
        end for
    end if
    descricao = "Buscando informações no TMDB..." : meta = ""
    if m.metadata.estado = "pronto"
        if m.metadata.imagem <> invalid and m.metadata.imagem <> "" then m.poster.uri = m.metadata.imagem
        descricao = m.metadata.sinopse
        if descricao = "" then descricao = "Sinopse indisponível."
        if m.metadata.nota <> invalid then meta = "IMDb: " + m.metadata.nota.toStr() + "   "
        if m.metadata.duracao <> invalid and m.metadata.duracao > 0 then meta = meta + m.metadata.duracao.toStr() + " min   "
        if m.metadata.generos <> invalid
            for each g in m.metadata.generos : meta = meta + g + "  " : end for
        end if
    else if m.metadata.estado <> "pendente"
        descricao = "Sinopse indisponível."
    end if
    m.synopsis.text = status + Chr(10) + meta + Chr(10) + descricao
end sub
function formatoFonte(v as object) as string
    if v.formato_video <> invalid and v.formato_video <> "" then return v.formato_video
    if v.direto = true and v.formato = "MP4" then return "MP4"
    return "não informado"
end function
function nomeFonte(v as object) as string
    if v.direto = true
        nome = "Download direto: " + v.fonte
        if v.provedor <> invalid and v.provedor <> "" then nome = nome + " (" + v.provedor + ")"
        return nome
    end if
    return "Torrent: " + v.fonte
end function
sub showTempVersions()
    rows = []
    versoes = m.ficha.versoes
    if m.tempOrigin = "episode" then versoes = m.episode.versoes
    for each v in versoes
        label = nomeFonte(v) + " | " + v.episodio + " " + v.idioma + " " + v.qualidade
        label = label + " | Formato: " + formatoFonte(v)
        rows.push({label:label,data:v})
    end for
    if rows.count() = 0 then rows.push({label:"Nenhuma fonte disponível"})
    m.mode = "tempVersions" : showList("ASSISTIR | ESCOLHA A FONTE OU EPISÓDIO",rows)
    iniciarSeeds()
end sub
sub retomarComModo(fonte as object, historia as dynamic, origem as string)
    if historia = invalid or historia.historico = invalid then return
    modo = historia.historico.modo_reproducao
    if modo = "streaming" or modo = "assistir"
        iniciarRetomada(fonte,historia,origem,modo = "streaming")
    else
        m.resumeSource = fonte : m.resumeHistory = historia : m.resumeOrigin = origem
        m.mode = "resumeMode"
        showList("ESCOLHA COMO CONTINUAR",[{label:"Streaming do vídeo (experimental)",action:"streaming"},{label:"Assistir (baixar primeiro)",action:"assistir"}])
    end if
end sub
sub iniciarRetomada(fonte as object, historia as object, origem as string, experimental as boolean)
    m.tempOrigin = origem : m.streamingExperimental = experimental
    m.preparandoFonte = fonte
    payload = {id:fonte.id,experimental:experimental}
    if fonte.pacote_episodios = true
        if origem = "episode" and m.episode <> invalid
            payload.episodio_alvo = [m.episode.temporada,m.episode.numero]
        else
            texto = ""
            if historia.episodio <> invalid then texto = historia.episodio
            if historia.arquivo <> invalid then texto = texto + " " + historia.arquivo
            padrao = CreateObject("roRegex", "(?:s|t)([0-9]{1,2})[ ._-]*e([0-9]{1,3})", "i")
            partes = padrao.Match(texto)
            if partes.count() < 3
                m.message.text = "Não foi possível identificar o episódio salvo. Abra a temporada e selecione o episódio."
                return
            end if
            payload.episodio_alvo = [Val(partes[1]),Val(partes[2])]
        end if
    end if
    request("/api/assistir/iniciar",FormatJson(payload),"tempStarted")
end sub
sub showEpisodeTempVersions()
    showTempVersions()
end sub
sub showTempPlaybackActions()
    rows = []
    if m.currentVideo.historico <> invalid and m.currentVideo.historico.posicao > 3 then rows.push({label:"Continuar de onde parei",action:"resume"})
    rows.push({label:"Começar do zero",action:"restart"})
    rows.push({label:"Legenda: adiantar 1 segundo (ajuste " + m.captionShift.toStr() + "s)",action:"captionMinus"})
    rows.push({label:"Legenda: atrasar 1 segundo",action:"captionPlus"})
    m.mode = "tempVideoActions" : showList(m.currentVideo.arquivo,rows)
end sub
sub pollTemp()
    if m.tempSession = invalid or m.tempTask <> invalid then return
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/assistir/status"
    t.payload = FormatJson({sessao:m.tempSession})
    m.tempTask = t : m.tempTaskSession = m.tempSession : t.observeField("result", "tempStatusDone") : t.control = "RUN"
end sub
sub tempStatusDone()
    raw = m.tempTask.result : code = m.tempTask.status : taskSession = m.tempTaskSession : m.tempTask = invalid
    if m.tempSession = invalid or taskSession <> m.tempSession then return
    if code <> 200 then m.message.text = "Não foi possível consultar o download temporário." : return
    d = ParseJson(raw)
    if d = invalid then return
    if d.estado = "erro"
        if tentarOutraFonte() then return
        msg = d.mensagem : stopTemp() : showDetails() : m.message.text = msg : return
    end if
    if d.estado = "pronto" and m.mode = "tempPreparing" and d.videos <> invalid and d.videos.count() > 0
        m.tempProximo = d.proximo_episodio : m.tempAnterior = d.episodio_anterior : m.tempListaVideos = d.videos
        if d.videos_disponiveis <> invalid then m.tempListaVideos = d.videos_disponiveis
        if d.videos.count() = 1
            m.currentVideo = d.videos[0] : m.startFromZero = false : m.mode = "tempPlaying" : playVideo()
        else
            rows = []
            for each v in d.videos : rows.push({label:v.episodio + " " + v.arquivo,data:v}) : end for
            m.mode = "tempVideos" : showList("ESCOLHA O EPISÓDIO",rows)
        end if
    else if m.mode = "tempPreparing" and d.progresso <> invalid
        m.message.text = "Preparando vídeo: " + int(d.progresso*100).toStr() + "%"
        if d.mensagem <> invalid and d.mensagem <> "" then m.message.text = m.message.text + " | " + d.mensagem
        if d.progresso < 1 then m.message.text = m.message.text + " | Tempo restante: " + tempoRestante(d.tempo_restante_segundos)
    end if
end sub
function tentarOutraFonte() as boolean
    if m.fallbackTentado = true or m.preparandoFonte = invalid or m.ficha = invalid then return false
    atual = m.preparandoFonte
    if atual.temporada = invalid or atual.numero = invalid or m.ficha.episodios_ficha = invalid then return false
    for each ep in m.ficha.episodios_ficha
        if ep.temporada = atual.temporada and ep.numero = atual.numero and ep.versoes <> invalid
            for each alternativa in ep.versoes
                if alternativa.fonte = atual.fonte and alternativa.id <> atual.id and alternativa.provedor <> invalid and alternativa.provedor <> ""
                    m.fallbackTentado = true : m.preparandoFonte = alternativa
                    payload = {id:alternativa.id,experimental:m.streamingExperimental}
                    if alternativa.pacote_episodios = true then payload.episodio_alvo=[ep.temporada,ep.numero]
                    stopTemp() : m.tempOrigin = "details"
                    m.message.text = "Fonte indisponível; tentando " + alternativa.provedor + "."
                    request("/api/assistir/iniciar",FormatJson(payload),"tempStarted")
                    return true
                end if
            end for
        end if
    end for
    return false
end function
function tempoRestante(segundos as dynamic) as string
    if segundos = invalid then return "calculando"
    if segundos <= 0 then return "calculando"
    minutos = int((segundos + 59) / 60)
    if minutos < 60 then return minutos.toStr() + " min"
    horas = int(minutos / 60) : resto = minutos mod 60
    if resto = 0 then return horas.toStr() + " h"
    return horas.toStr() + " h " + resto.toStr() + " min"
end function
sub stopTemp()
    if m.tempSession = invalid then return
    m.tempTimer.control = "stop"
    payload = {sessao:m.tempSession}
    if m.currentVideo <> invalid and m.video.duration > 0
        payload.id = m.currentVideo.id : payload.posicao = m.video.position : payload.duracao = m.video.duration
    end if
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/assistir/parar" : t.payload = FormatJson(payload)
    m.tempStopTask = t : t.control = "RUN" : m.tempSession = invalid
end sub
sub returnTempOrigin()
    if m.tempOrigin = "episode" then showEpisodeDetail() else showDetails()
end sub
sub showTitleVersions()
    rows = []
    for each v in m.ficha.versoes
        label = nomeFonte(v) + " | " + v.episodio + " " + v.idioma + " " + v.qualidade
        label = label + " " + v.tamanho
        label = label + " | Formato: " + formatoFonte(v)
        if v.download <> invalid then label = label + " | " + estadoDownload(v.download) + " " + int(v.download.progress*100).toStr() + "%" else label = label + " | Disponível"
        rows.push({label:label,data:v})
    end for
    if rows.count() = 0 then rows.push({label:"Nenhuma versão disponível"})
    m.mode = "titleVersions" : showList("DOWNLOADS E OUTRAS FONTES",rows)
    iniciarSeeds()
end sub
sub iniciarSeeds()
    m.seedsTimer.control = "stop" : m.seedsAttempts = 0
    temTorrent = false
    for i = 0 to m.rows.count()-1
        row = m.rows[i] : row.ordemOriginal = i : row.seedsOrdenacao = -1
        if row.data <> invalid and row.data.hash <> invalid and row.data.hash <> "" and row.data.direto <> true
            temTorrent = true
        end if
    end for
    if temTorrent then consultarSeeds() : m.seedsTimer.control = "start"
end sub
sub consultarSeeds()
    if m.mode <> "tempVersions" and m.mode <> "titleVersions" and m.mode <> "seasonVersions" then m.seedsTimer.control = "stop" : return
    if m.seedsTask <> invalid then return
    if m.seedsAttempts >= 24
        m.seedsTimer.control = "stop"
        for i = 0 to m.rows.count()-1
            label = m.rows[i].label
            label = label.replace("Formato: consultando", "Formato: não informado")
            label = label.replace("Seeds: consultando", "Seeds: indisponível")
            m.rows[i].label = label : m.list.content.getChild(i).title = label
        end for
        return
    end if
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/seeds?url=" + m.item.pagina
    m.seedsTask = t : m.seedsTaskPage = m.item.pagina : m.seedsAttempts = m.seedsAttempts + 1
    t.observeField("result", "seedsDone") : t.control = "RUN"
end sub
sub seedsDone()
    raw = m.seedsTask.result : code = m.seedsTask.status : page = m.seedsTaskPage : m.seedsTask = invalid
    if (m.mode <> "tempVersions" and m.mode <> "titleVersions" and m.mode <> "seasonVersions") or m.item.pagina <> page then return
    d = invalid
    if code >= 200 and code < 300 then d = ParseJson(raw)
    pending = false
    for i = 0 to m.rows.count()-1
        row = m.rows[i] : v = row.data
        if v <> invalid and v.hash <> invalid and v.hash <> "" and v.direto <> true
            label = row.label
            at = Instr(1,label," | Seeds:")
            if at > 0 then label = Left(label,at-1)
            data = invalid
            if d <> invalid then data = d[v.hash]
            row.seedsOrdenacao = -1
            if data <> invalid
                if data.estado = "pronto" and data.seeds <> invalid then row.seedsOrdenacao = data.seeds
                if data.formato_estado <> invalid
                    formatText = formatoFonte(v)
                    if data.formato_estado = "pronto" and data.formato_video <> invalid
                        v.formato_video = data.formato_video : formatText = formatoFonte(v)
                    else if data.formato_estado = "consultando" and formatText = "não informado"
                        formatText = "consultando" : pending = true
                    end if
                    fmt = Instr(1,label," | Formato: ")
                    if fmt > 0
                        fim = Instr(fmt+12,label," | ")
                        if fim > 0 then label = Left(label,fmt-1) + " | Formato: " + formatText + Mid(label,fim) else label = Left(label,fmt-1) + " | Formato: " + formatText
                    end if
                end if
            end if
            if data = invalid or data.estado = invalid or data.estado = "indisponivel"
                label = label + " | Seeds: indisponível"
            else if data.estado = "consultando"
                label = label + " | Seeds: consultando" : pending = true
            else
                prefixo = "~"
                if data.origem = "conectados" then prefixo = "≥"
                label = label + " | Seeds: " + prefixo + data.seeds.toStr()
            end if
            row.label = label
        end if
    end for
    ordenarFontesSeeds()
    if not pending then m.seedsTimer.control = "stop"
end sub
sub ordenarFontesSeeds()
    if m.rows = invalid or m.rows.count() = 0 then return
    foco = m.list.itemFocused : focado = -1
    if foco >= 0 and foco < m.rows.count() then focado = m.rows[foco].ordemOriginal
    ordenadas = []
    for each row in m.rows
        row.grupoOrdenacao = 2
        if type(row.data) = "roAssociativeArray"
            if row.data.direto = true
                row.grupoOrdenacao = 0
            else if row.seedsOrdenacao >= 0
                row.grupoOrdenacao = 1
            end if
        end if
        ordenadas.push(row)
    end for
    ordenadas.sortBy("ordemOriginal")
    ordenadas.sortBy("seedsOrdenacao", "r")
    ordenadas.sortBy("grupoOrdenacao")
    mudou = false : novoFoco = 0
    for i = 0 to ordenadas.count()-1
        if ordenadas[i].ordemOriginal <> m.rows[i].ordemOriginal then mudou = true
        if ordenadas[i].ordemOriginal = focado then novoFoco = i
    end for
    if mudou
        content = CreateObject("roSGNode", "ContentNode")
        for each row in ordenadas
            c = content.createChild("ContentNode") : c.title = row.label
        end for
        m.rows = ordenadas : m.list.content = content
        m.list.jumpToItem = novoFoco
    else
        for i = 0 to m.rows.count()-1
            m.list.content.getChild(i).title = m.rows[i].label
        end for
    end if
end sub
sub showTitleDownloadActions()
    rows = [{label:"Pausar",action:"pausar"},{label:"Continuar download",action:"continuar"},{label:"Excluir download e arquivo",action:"excluir"}]
    m.mode = "titleDownloadActions" : showList("DOWNLOAD | " + estadoDownload(m.download),rows)
end sub
sub showTitleVideos()
    rows = []
    for each v in m.ficha.videos
        label = v.episodio + " " + v.arquivo
        if v.streaming = true then label = "Baixando | " + label
        if v.historico <> invalid and v.historico.posicao > 3 then label = "▶ " + label + " | " + int(v.historico.posicao/60).toStr() + " min"
        rows.push({label:label,data:v})
    end for
    m.mode = "titleVideos" : showList("VÍDEOS E EPISÓDIOS BAIXADOS",rows)
end sub
sub showTitlePlaybackActions()
    rows = []
    if m.currentVideo.historico <> invalid and m.currentVideo.historico.posicao > 3 then rows.push({label:"Continuar de onde parei",action:"resume"})
    rows.push({label:"Começar do zero",action:"restart"})
    rows.push({label:"Legenda: adiantar 1 segundo (ajuste " + m.captionShift.toStr() + "s)",action:"captionMinus"})
    rows.push({label:"Legenda: atrasar 1 segundo",action:"captionPlus"})
    m.mode = "titlePlaybackActions" : showList(m.currentVideo.arquivo,rows)
end sub
sub showSort()
    m.mode = "sorting"
    showList("ORDENAR CATÁLOGO",[{label:"Nome A–Z",action:"nome"},{label:"Nota IMDb mais alta",action:"nota"},{label:"Lançamento mais recente",action:"data"}])
end sub
sub showTipo()
    m.mode = "tipos"
    showList("FILTRAR POR TIPO",[{label:"Todos",action:""},{label:"Séries",action:"tv"},{label:"Filmes",action:"movie"}])
end sub
sub showEpisodes()
    rows = []
    if m.metadata <> invalid and m.metadata.episodios <> invalid
        for each ep in m.metadata.episodios
            rows.push({label:"Ep. " + ep.numero.toStr() + " — " + ep.nome, data:ep})
        end for
    end if
    if rows.count() = 0 then rows.push({label:"Dados de episódios indisponíveis"})
    m.mode = "episodes" : showList("EPISÓDIOS | " + m.item.nome, rows)
    m.message.text = "Informações TMDB; episódios podem não estar baixados."
end sub
sub showSeasonList()
    seasons = [] : rows = [] : seen = {}
    if m.ficha.temporadas <> invalid
        for each season in m.ficha.temporadas
            if seen[season.toStr()] = invalid then seasons.push(season) : seen[season.toStr()] = true
        end for
    end if
    if m.ficha.episodios_ficha <> invalid
        for each ep in m.ficha.episodios_ficha
            if ep.temporada <> invalid
                if seen[ep.temporada.toStr()] = invalid then seasons.push(ep.temporada) : seen[ep.temporada.toStr()] = true
            end if
        end for
    end if
    seasons.sort()
    for each season in seasons
        rows.push({label:season.toStr() + "ª temporada",action:"seasonEntry",data:season})
    end for
    if rows.count() = 0 then rows.push({label:"Nenhuma temporada identificada"})
    m.mode = "seasons" : showList("TEMPORADAS | " + m.item.nome,rows)
end sub
sub showSeasonDetail()
    rows = [] : versions = []
    for each v in m.ficha.versoes
        if v.temporada = m.season then versions.push(v)
    end for
    if m.ficha.episodios_ficha <> invalid
        for each ep in m.ficha.episodios_ficha
            if ep.temporada = m.season then rows.push({label:"EP " + ep.numero.toStr() + " · " + ep.nome,action:"episodeEntry",data:ep})
        end for
    end if
    if versions.count() > 0 then rows.push({label:"Fontes e downloads da temporada",action:"seasonVersions",data:versions})
    if rows.count() = 0 then rows.push({label:"Nenhum episódio identificado"})
    m.mode = "seasonDetail" : showList("TEMPORADA " + m.season.toStr(),rows)
end sub
sub showSeasonVersions()
    rows = []
    for each v in m.seasonVersions
        label = nomeFonte(v) + " | " + v.episodio + " " + v.idioma + " " + v.qualidade
        label = label + " | Formato: " + formatoFonte(v)
        rows.push({label:label,data:v})
    end for
    m.mode = "seasonVersions" : showList("FONTES DA TEMPORADA",rows)
    iniciarSeeds()
end sub
sub showSeasonVersionActions()
    rows = [{label:"Assistir (cache temporário)",action:"watch"}]
    rows.push({label:"Streaming do vídeo (experimental)",action:"stream"})
    if m.selectedVersion.download <> invalid
        rows.push({label:"Gerenciar download",action:"manage"})
    else
        rows.push({label:"Baixar no PC",action:"download"})
    end if
    m.mode = "seasonVersionActions" : showList("ESCOLHA UMA AÇÃO",rows)
end sub
sub showEpisodeDetail()
    if m.episode = invalid then return
    ep = m.episode : rows = [] : recent = invalid : recentSource = invalid : m.episodeResumeHistory = invalid
    if ep.videos <> invalid
        for each v in ep.videos
            if recent = invalid then recent = v
            if v.historico <> invalid
                if recent.historico = invalid or v.historico.atualizado > recent.historico.atualizado then recent = v
            end if
        end for
    end if
    if ep.historico <> invalid and m.ficha.historico <> invalid and ep.versoes <> invalid
        for each h in m.ficha.historico
            if h.historico.atualizado = ep.historico.atualizado
                m.episodeResumeHistory = h
                for each v in ep.versoes
                    if v.hash = h.hash and v.hash <> "" then recentSource = v : exit for
                end for
                exit for
            end if
        end for
    end if
    resumeDownloaded = false
    if recent <> invalid
        if recent.historico <> invalid and ep.historico <> invalid
            if recent.historico.atualizado = ep.historico.atualizado then resumeDownloaded = true
        end if
    end if
    if m.episodeResumeHistory <> invalid and recentSource <> invalid
        modo = m.episodeResumeHistory.historico.modo_reproducao
        if modo = "streaming" or modo = "assistir" then resumeDownloaded = false
    end if
    if resumeDownloaded then rows.push({label:"▶ Continuar de onde parei",action:"epResume",data:recent})
    if not resumeDownloaded and recentSource <> invalid then rows.push({label:"▶ Continuar de onde parei",action:"epResumeTemp",data:recentSource})
    if recent <> invalid
        rows.push({label:"Começar do zero",action:"epRestart",data:recent})
        rows.push({label:"Vídeos baixados",action:"epVideos"})
    end if
    if ep.versoes <> invalid
        if ep.versoes.count() > 0
            rows.push({label:"Downloads e outras fontes",action:"epVersions"})
            if resumeDownloaded or recentSource <> invalid
                rows.push({label:"▶ Assistir outra fonte (temporário)",action:"epTemp"})
            else
                rows.push({label:"▶ Assistir (baixar primeiro)",action:"epTemp"})
            end if
            rows.push({label:"▶ Streaming do vídeo (experimental)",action:"epExperimental"})
        end if
    end if
    rows.push({label:"Baixar legenda PT-BR",action:"epSubtitles"})
    m.mode = "episodeDetail"
    showList("T" + ep.temporada.toStr() + " · EP " + ep.numero.toStr() + " | " + ep.nome,rows)
    m.list.numRows = 4 : m.poster.uri = ep.imagem
    m.synopsis.visible = true : m.synopsis.text = ep.sinopse
    if m.synopsis.text = "" then m.synopsis.text = "Sinopse indisponível."
end sub
sub showEpisodeVideos()
    rows = []
    for each v in m.episode.videos
        rows.push({label:v.arquivo,data:v})
    end for
    m.mode = "episodeVideos" : showList("VÍDEOS BAIXADOS",rows)
end sub
sub showEpisodePlaybackActions()
    rows = []
    if m.currentVideo.historico <> invalid
        if m.currentVideo.historico.posicao > 0 then rows.push({label:"Continuar de onde parei",action:"resume"})
    end if
    rows.push({label:"Começar do zero",action:"restart"})
    rows.push({label:"Legenda: adiantar 1 segundo (ajuste " + m.captionShift.toStr() + "s)",action:"captionMinus"})
    rows.push({label:"Legenda: atrasar 1 segundo",action:"captionPlus"})
    m.mode = "episodePlaybackActions" : showList(m.currentVideo.arquivo,rows)
end sub
sub showCast()
    rows = []
    if m.metadata <> invalid and m.metadata.elenco <> invalid
        for each person in m.metadata.elenco
            rows.push({label:person.nome + " | " + person.personagem, data:person})
        end for
    end if
    if rows.count() = 0 then rows.push({label:"Elenco indisponível"})
    m.mode = "cast" : showList("ELENCO | " + m.item.nome, rows)
end sub
sub showCredits()
    m.mode = "credits"
    showList("SOBRE / CRÉDITOS", [{label:"Dados e imagens: The Movie Database (TMDB)"},{label:"This product uses the TMDB API but is not endorsed or certified by TMDB."}])
    m.poster.uri = "pkg:/images/tmdb.png"
end sub
sub showDownloadActions()
    m.mode = "downloadActions"
    rows = [{label:"Pausar", action:"pausar"}, {label:"Continuar", action:"continuar"}, {label:"Excluir download e arquivo", action:"excluir"}]
    if m.download.progress >= 1 and m.download.direto <> true then rows.push({label:"Ver arquivos", action:"files"})
    showList(m.download.nome, rows)
end sub
sub showVideoActions()
    m.mode = "videoActions"
    rows = [{label:"Assistir / continuar", action:"play"}]
    rows.push({label:"Legenda: adiantar 1 segundo (ajuste " + m.captionShift.toStr() + "s)",action:"captionMinus"})
    rows.push({label:"Legenda: atrasar 1 segundo",action:"captionPlus"})
    if m.currentVideo.direto <> true then rows.push({label:"Converter para MP4 e apagar original", action:"convert"})
    showList(m.currentVideo.titulo, rows)
end sub
sub confirmAction(title as string, action as string)
    m.confirmAction = action
    dialog = CreateObject("roSGNode", "Dialog")
    dialog.title = title
    dialog.buttons = ["Cancelar", "Confirmar"]
    dialog.observeField("buttonSelected", "confirmed")
    m.top.dialog = dialog
end sub
sub confirmed()
    selectedButton = m.top.dialog.buttonSelected
    m.top.dialog.close = true
    if selectedButton <> 1 then return
    if m.confirmAction = "deleteTitle" then request("/api/controle", FormatJson({hash:m.download.hash, acao:"excluir"}), "titleControlled")
    if m.confirmAction = "delete" then request("/api/controle", FormatJson({hash:m.download.hash, acao:"excluir"}), "controlled")
    if m.confirmAction = "extract" then request("/api/extrair", FormatJson({hash:m.download.hash, indice:m.file.indice}), "extract")
    if m.confirmAction = "convert" then request("/api/converter", FormatJson({id:m.currentVideo.id}), "convert")
end sub
sub searchDialog()
    d = CreateObject("roSGNode", "StandardKeyboardDialog")
    d.title = "Buscar título" : d.buttons = ["Buscar", "Cancelar"]
    d.observeField("buttonSelected", "searchDone")
    m.top.dialog = d
end sub
sub searchDone()
    d = m.top.dialog
    button = d.buttonSelected : q = d.text
    d.close = true
    if button = 0 then m.query = q : m.page = 0 : loadCatalog()
end sub
sub buscarLegendasRoku(episodio as boolean)
    m.subtitleContext = {pagina:m.item.pagina,nome:m.item.nome,temporada:0,episodio:0}
    if episodio then m.subtitleContext.temporada = m.episode.temporada : m.subtitleContext.episodio = m.episode.numero
    request("/api/legendas/buscar", FormatJson(m.subtitleContext), "subtitleResults")
end sub
sub playVideo()
    v = m.currentVideo
    ctx = {pagina:v.pagina,nome:v.titulo,arquivo:v.arquivo,episodio_texto:v.episodio,temporada:0,episodio:0}
    request("/api/legendas/listar", FormatJson(ctx), "subtitlePlay")
end sub
sub iniciarVideo()
    v = m.currentVideo
    m.nextButton.visible = false : m.nextVideo = invalid : m.anteriorVideo = invalid : m.nextShown = false
    node = CreateObject("roSGNode", "ContentNode")
    if v.hls = true and v.url <> invalid then node.url = m.base + v.url else node.url = m.base + "/video/" + v.id
    node.title = v.titulo
    tracks = []
    if m.playSubtitles <> invalid
        for each legend in m.playSubtitles
            tracks.push({Language:"por",Description:"Português (Brasil) - " + legend.nome,TrackName:m.base + "/legendas/" + legend.id + ".srt?ajuste=" + m.captionShift.toStr()})
        end for
    end if
    if tracks.count() > 0 then node.SubtitleTracks = tracks
    node.HttpHeaders = ["Cookie: acesso=" + m.token]
    name = LCase(v.arquivo)
    if v.hls = true
        node.streamformat = "hls"
    else if right(name, 4) = ".mkv"
        node.streamformat = "mkv"
    else
        node.streamformat = "mp4"
    end if
    if not m.startFromZero and v.historico <> invalid and v.historico.posicao > 0 then node.playStart = v.historico.posicao
    m.startFromZero = false
    node.live = false
    m.video.content = node : m.video.visible = true : m.top.setFocus(true)
    m.video.control = "play"
    m.fastForwardArmed = false : m.rewindArmed = false
    m.lastPosition = 0 : m.firstProgressSaved = false
    procurarProximoEpisodio(v)
end sub

sub procurarProximoEpisodio(v as object)
    if v.pagina = invalid or v.pagina = "" then return
    if m.tempSession <> invalid
        if m.tempProximo <> invalid then m.nextVideo = {tempNext:true,direcao:1}
        if m.tempAnterior <> invalid then m.anteriorVideo = {tempNext:true,direcao:-1}
    end if
    if m.nextTask <> invalid then m.nextTask.unobserveField("result")
    if m.tempSession <> invalid
        if m.ficha <> invalid then encontrarProximoEpisodio(m.ficha)
        return
    end if
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/roku/ficha?url=" + v.pagina
    t.addFields({videoId:v.id})
    m.nextTask = t
    t.observeField("result", "proximoEpisodioResponse")
    t.control = "RUN"
end sub

sub proximoEpisodioResponse()
    t = m.nextTask
    if t = invalid then return
    if t.status <> 200 or m.currentVideo = invalid or not m.video.visible then return
    if t.videoId <> m.currentVideo.id then return
    d = ParseJson(t.result)
    if d = invalid then return
    encontrarProximoEpisodio(d)
end sub

sub encontrarProximoEpisodio(d as object)
    if d.episodios_ficha = invalid then return
    atual = invalid
    for each ep in d.episodios_ficha
        if ep.videos <> invalid
            for each video in ep.videos
                if video.id = m.currentVideo.id then atual = ep : exit for
            end for
        end if
        if atual <> invalid then exit for
    end for
    if atual = invalid and m.tempSession <> invalid
        ' Sessões temporárias não aparecem na biblioteca; identifique o episódio pelo nome.
        texto = ""
        if m.currentVideo.episodio <> invalid then texto = m.currentVideo.episodio
        if m.currentVideo.arquivo <> invalid then texto = texto + " " + m.currentVideo.arquivo
        padrao = CreateObject("roRegex", "(?:s|t)([0-9]{1,2})[ ._-]*e([0-9]{1,3})", "i")
        partes = padrao.Match(texto)
        if partes.count() >= 3
            for each ep in d.episodios_ficha
                if ep.temporada = Val(partes[1]) and ep.numero = Val(partes[2]) then atual = ep : exit for
            end for
        end if
    end if
    if atual = invalid then return
    if m.nextVideo = invalid then m.nextVideo = acharEpisodio(d,atual,1)
    if m.anteriorVideo = invalid then m.anteriorVideo = acharEpisodio(d,atual,-1)
    atualizarBotaoProximo()
end sub

function acharEpisodio(d as object, atual as object, direcao as integer) as dynamic
    alvo = invalid
    for each ep in d.episodios_ficha
        if ep.temporada = atual.temporada and ep.numero = atual.numero + direcao then alvo = ep : exit for
    end for
    if alvo = invalid and direcao = 1
        for each ep in d.episodios_ficha
            if ep.temporada = atual.temporada and ep.numero > atual.numero then return invalid
        end for
        for each ep in d.episodios_ficha
            if ep.temporada = atual.temporada + 1 and ep.numero = 1 then alvo = ep : exit for
        end for
    else if alvo = invalid and direcao = -1 and atual.numero = 1
        for each ep in d.episodios_ficha
            if ep.temporada = atual.temporada - 1
                if alvo = invalid then alvo = ep else if ep.numero > alvo.numero then alvo = ep
            end if
        end for
    end if
    if alvo = invalid then return invalid
    if m.tempSession <> invalid
        if m.tempListaVideos <> invalid
            padrao = CreateObject("roRegex", "(?:s|t)([0-9]{1,2})[ ._-]*e([0-9]{1,3})", "i")
            for each video in m.tempListaVideos
                texto = video.episodio + " " + video.arquivo : partes = padrao.Match(texto)
                if partes.count() >= 3 and Val(partes[1]) = alvo.temporada and Val(partes[2]) = alvo.numero then return {tempVideo:video}
            end for
        end if
        if alvo.versoes <> invalid and alvo.versoes.count() > 0
            fonte = invalid : mesmaFonte = invalid
            for each versao in alvo.versoes
                if versao.fonte = m.currentVideo.fonte
                    if mesmaFonte = invalid then mesmaFonte = versao
                    if versao.provedor <> invalid and m.currentVideo.provedor <> invalid and versao.provedor = m.currentVideo.provedor then fonte = versao : exit for
                end if
            end for
            if fonte = invalid then fonte = mesmaFonte
            if fonte = invalid then return invalid
            return {tempSource:fonte,temporada:alvo.temporada,numero:alvo.numero}
        end if
        return invalid
    end if
    if alvo.videos <> invalid
        mesmaFonte = invalid
        for each video in alvo.videos
            if video.fonte = m.currentVideo.fonte
                if mesmaFonte = invalid then mesmaFonte = video
                if video.provedor <> invalid and m.currentVideo.provedor <> invalid and video.provedor = m.currentVideo.provedor then return video
            end if
        end for
        return mesmaFonte
    end if
    return invalid
end function

sub atualizarBotaoProximo()
    m.nextButton.visible = false
end sub

sub nextEpisodeSelected()
    navegarEpisodio(1)
end sub

sub navegarEpisodio(direcao as integer)
    if not m.video.visible then return
    proximo = m.nextVideo
    if direcao = -1 then proximo = m.anteriorVideo
    if proximo = invalid
        saveProgress() : stopTemp() : m.video.control = "stop" : m.video.visible = false
        m.nextButton.visible = false : showDetails()
        if direcao = 1 then m.message.text = "Próximo episódio não encontrado." else m.message.text = "Episódio anterior não encontrado."
        return
    end if
    if proximo.tempVideo <> invalid and m.tempSession <> invalid
        saveProgress() : m.nextButton.visible = false : m.video.control = "stop" : m.video.visible = false
        m.currentVideo = proximo.tempVideo : m.startFromZero = false : playVideo() : return
    end if
    if proximo.tempSource <> invalid and m.tempSession <> invalid
        m.preparandoFonte = proximo.tempSource
        m.fallbackTentado = false
        payload={id:proximo.tempSource.id,experimental:m.streamingExperimental}
        if proximo.tempSource.pacote_episodios = true then payload.episodio_alvo=[proximo.temporada,proximo.numero]
        saveProgress() : stopTemp() : m.nextButton.visible = false : m.video.control = "stop" : m.video.visible = false
        m.tempOrigin = "details" : request("/api/assistir/iniciar",FormatJson(payload),"tempStarted") : return
    end if
    if proximo.tempNext = true and m.tempSession <> invalid
        payload={sessao:m.tempSession,id:m.currentVideo.id,posicao:m.video.position,duracao:m.video.duration,direcao:direcao}
        saveProgress() : m.nextButton.visible = false : m.video.control = "stop" : m.video.visible = false
        m.nextVideo = invalid : request("/api/assistir/proximo",FormatJson(payload),"tempNextStarted")
        return
    end if
    saveProgress() : stopTemp()
    m.nextButton.visible = false : m.video.control = "stop" : m.video.visible = false
    m.currentVideo = proximo : m.startFromZero = true
    playVideo()
end sub

sub videoPosition()
    atualizarBotaoProximo()
    if m.video.position > 0 and m.video.duration > 0 and not m.firstProgressSaved
        m.firstProgressSaved = true : m.lastPosition = m.video.position : saveProgress()
    end if
    if m.video.position > 0 and abs(m.video.position - m.lastPosition) >= 15
        m.lastPosition = m.video.position
        saveProgress()
    end if
end sub
sub saveProgress()
    if m.currentVideo = invalid or m.video.duration <= 0 then return
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/progresso"
    t.payload = FormatJson({id:m.currentVideo.id, posicao:m.video.position, duracao:m.video.duration,sessao:m.tempSession})
    clock = CreateObject("roDateTime")
    m.currentVideo.historico = {posicao:m.video.position, duracao:m.video.duration, atualizado:clock.asSeconds()}
    m.fichaNeedsRefresh = true
    m.progressPending = t.payload
    if m.progressTask = invalid then sendProgress()
end sub
sub sendProgress()
    if m.progressPending = invalid or m.progressPending = "" then return
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/progresso"
    t.payload = m.progressPending : m.progressPending = ""
    m.progressTask = t
    t.observeField("result", "progressDone")
    t.control = "RUN"
end sub
sub progressDone()
    m.progressTask = invalid
    if m.progressPending <> invalid and m.progressPending <> "" then sendProgress()
end sub
sub videoState()
    if m.video.state = "paused" then saveProgress()
    if m.video.state = "error"
        m.nextButton.visible = false
        wasTemp = m.tempSession <> invalid
        stopTemp() : m.video.visible = false : m.list.setFocus(true)
        if wasTemp then returnTempOrigin()
        m.message.text = "Não foi possível reproduzir este formato no Roku. Confira o arquivo ou converta pelo catálogo."
    else if m.video.state = "finished"
        if m.nextVideo <> invalid and m.nextVideo.tempNext = true and m.tempSession <> invalid then nextEpisodeSelected() : return
        m.nextButton.visible = false
        wasTemp = m.tempSession <> invalid
        saveProgress() : stopTemp() : m.video.visible = false : m.list.setFocus(true)
        if wasTemp then returnTempOrigin()
    end if
end sub
function onKeyEvent(key as string, press as boolean) as boolean
    if not press then return false
    if m.video.visible and m.currentVideo <> invalid and (key = "fastforward" or key = "rewind")
        serie = false
        if m.ficha <> invalid
            if m.ficha.tipo_obra = "tv" then serie = true
            if m.ficha.metadata <> invalid and m.ficha.metadata.tipo = "tv" then serie = true
        end if
        if serie
            if key = "fastforward"
                if m.fastForwardArmed and m.fastForwardClock.TotalMilliseconds() <= 1200 then m.fastForwardArmed = false : navegarEpisodio(1) : return true
                m.fastForwardClock.Mark() : m.fastForwardArmed = true : m.rewindArmed = false
            else
                if m.rewindArmed and m.rewindClock.TotalMilliseconds() <= 1200 then m.rewindArmed = false : navegarEpisodio(-1) : return true
                m.rewindClock.Mark() : m.rewindArmed = true : m.fastForwardArmed = false
            end if
        end if
        destino = m.video.position
        if key = "rewind" then destino = destino - 10 else destino = destino + 10
        if destino < 0 then destino = 0
        m.video.seek = destino
        return true
    end if
    if m.video.visible and m.nextButton.hasFocus() and (key = "up" or key = "back")
        m.top.setFocus(true)
        return true
    end if
    if m.video.visible and m.currentVideo <> invalid and not m.nextButton.hasFocus()
        if key = "play" or key = "OK"
            if m.video.state = "paused" then m.video.control = "resume" else m.video.control = "pause"
            return true
        end if
        if key = "left" or key = "right" or key = "rewind" or key = "fastforward"
            destino=m.video.position
            if key = "left" or key = "rewind" then destino=destino-10 else destino=destino+10
            if destino < 0 then destino=0
            m.video.seek=destino
            return true
        end if
    end if
    if key = "options" and m.mode = "catalog" and m.grid.visible
        showMenu()
        return true
    end if
    if key = "back"
        if m.video.visible
            wasTemp = m.tempSession <> invalid
            m.nextButton.visible = false
            saveProgress() : stopTemp() : m.video.control = "stop" : m.video.visible = false : m.list.setFocus(true)
            if wasTemp then returnTempOrigin()
        else if m.mode = "tempPreparing" or m.mode = "tempVideos" or m.mode = "tempVideoActions"
            stopTemp() : returnTempOrigin()
        else if m.mode = "subtitleResults"
            if m.subtitleContext.episodio > 0 then showEpisodeDetail() else showDetails()
        else if m.mode = "tempVersions"
            if m.tempOrigin = "episode" then showEpisodeDetail() else showDetails()
        else if m.mode = "resumeMode"
            if m.resumeOrigin = "episode" then showEpisodeDetail() else showDetails()
        else if m.mode = "menu"
            return false
        else if m.mode = "titlePlaybackActions"
            showTitleVideos()
        else if m.mode = "titleDownloadActions"
            showTitleVersions()
        else if m.mode = "titleVersions" or m.mode = "titleVideos"
            showDetails()
        else if m.mode = "seasonVersionActions"
            showSeasonVersions()
        else if m.mode = "seasonVersions"
            if m.versionsOrigin = "episode" then showEpisodeDetail() else showSeasonDetail()
        else if m.mode = "seasonDetail"
            showSeasonList()
        else if m.mode = "seasons"
            showDetails()
        else if m.mode = "episodeDetail"
            if m.season <> invalid then showSeasonDetail() else showDetails()
        else if m.mode = "episodeVideos"
            showEpisodeDetail()
        else if m.mode = "episodePlaybackActions"
            showEpisodeVideos()
        else if m.mode = "versions" or m.mode = "cast" or m.mode = "episodes"
            showDetails()
        else if m.mode = "details"
            if m.selectedPage <> invalid then m.page = m.selectedPage
            loadCatalog()
        else if m.mode = "downloadActions" or m.mode = "files"
            request("/api/roku/downloads", "", "downloads")
        else if m.mode = "videoActions"
            request("/api/biblioteca", "", "library")
        else
            showMenu()
        end if
        return true
    end if
    return false
end function
