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
    m.friendsCredits = invalid : m.friendsPlayback = false : m.friendsCue = invalid
    m.fastForwardClock = CreateObject("roTimespan") : m.fastForwardArmed = false
    m.tempProximo = invalid : m.tempAnterior = invalid : m.tempListaVideos = []
    m.anteriorVideo = invalid : m.rewindClock = CreateObject("roTimespan") : m.rewindArmed = false
    m.captionShift = 0
    m.detailPanel = m.top.findNode("detailPanel")
    m.detailButtons = m.detailPanel.findNode("detailActions")
    m.detailButtons.observeField("buttonSelected", "detailSelected")
    m.synopsis = m.detailPanel.findNode("synopsis")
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
    m.requestTimer = m.top.findNode("requestTimer")
    m.requestTimer.observeField("fire", "verificarPedido")
    m.requestClock = CreateObject("roTimespan")
    m.streamingTimer = m.top.findNode("streamingTimer")
    m.streamingTimer.observeField("fire", "refreshStreamingFilter")
    m.tempSession = invalid : m.tempTask = invalid : m.streamingExperimental = false
    m.list.observeField("itemSelected", "selected")
    m.list.observeField("itemFocused", "focused")
    m.video.observeField("state", "videoState")
    m.video.observeField("position", "videoPosition")
    m.hlsInicioPendente = false
    m.hlsReabertura = invalid
    m.hlsRetomadaRelogio = CreateObject("roTimespan")
    m.video.notificationInterval = 5
    m.actor = "" : m.page = 0 : m.query = "" : m.sort = "nome" : m.genre = "" : m.tipo = "" : m.streaming = "" : m.mode = "menu" : m.lastPosition = 0
    m.continuar = [] : m.continuarCount = 0 : m.favoritosAtivo = false
    m.genreName = "" : m.streamingName = "" : m.saga = "" : m.sagaName = ""
    m.activeFilters = m.top.findNode("activeFilters")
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
    m.detailPanel.visible = false : m.list.numRows = 9
    m.activeFilters.visible = false
    m.list.visible = true : m.grid.visible = false : m.poster.visible = true
    m.top.findNode("header").visible = true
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
    m.detailPanel.visible = false
    m.activeFilters.text = descricaoFiltros()
    m.activeFilters.visible = m.mode = "catalog"
    m.gridUpdating = true
    m.list.visible = false : m.poster.visible = false : m.grid.visible = true
    m.top.findNode("header").visible = true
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
    m.pageTask.path = "/api/roku/catalogo?favoritos=" + favoritoParam() + "&pagina=" + (m.page+1).toStr() + "&ordem=" + m.sort + "&genero=" + m.genre + "&tipo=" + m.tipo + "&ator=" + m.actor + "&streaming=" + m.streaming + "&saga=" + m.saga + "&busca=" + m.query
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
function nomeOrdem() as string
    if m.favoritosAtivo then return "Adicionados recentemente"
    if m.sort = "nota" then return "Nota IMDb"
    if m.sort = "data" then return "Lançamento"
    return "Nome A–Z"
end function
function nomeTipo() as string
    if m.tipo = "movie" then return "Filmes"
    if m.tipo = "tv" then return "Séries"
    return ""
end function
function descricaoFiltros() as string
    texto = "Ordem: " + nomeOrdem()
    if m.tipo <> "" then texto = texto + "   ·   Tipo: " + nomeTipo()
    if m.genre <> "" then texto = texto + "   ·   Gênero: " + m.genreName
    if m.streaming <> "" then texto = texto + "   ·   Streaming: " + m.streamingName
    if m.saga <> "" then texto = texto + "   ·   Saga: " + m.sagaName
    return texto
end function
sub showMenu()
    m.mode = "menu"
    genero = "Gênero"
    if m.genre <> "" then genero = genero + " · " + m.genreName
    tipo = "Tipo"
    if m.tipo <> "" then tipo = tipo + " · " + nomeTipo()
    streaming = "Streaming"
    if m.streaming <> "" then streaming = streaming + " · " + m.streamingName
    saga = "Sagas"
    if m.saga <> "" then saga = saga + " · " + m.sagaName
    rows = [{label:"Catálogo", action:"catalog"}, {label:"Favoritos", action:"favorites"}, {label:"Continuar assistindo", action:"continueList"}, {label:"Buscar título", action:"search"}]
    if not m.favoritosAtivo then rows.push({label:"Ordem · " + nomeOrdem(), action:"sort"})
    rows.append([{label:tipo, action:"tipo"}, {label:genero, action:"genre"}, {label:streaming, action:"streamingFilter"}, {label:saga, action:"sagaFilter"}])
    if (not m.favoritosAtivo and m.sort <> "nome") or m.tipo <> "" or m.genre <> "" or m.streaming <> "" or m.saga <> "" then rows.push({label:"Limpar todos os filtros",action:"clearFilters"})
    rows.append([{label:"Downloads", action:"downloads"}, {label:"Vídeos baixados", action:"library"}, {label:"Buscar novos títulos", action:"refresh"}, {label:"Estado das importações", action:"importStatus"}, {label:"Sobre / créditos TMDB", action:"credits"}])
    showList("Draquinhaflix",rows)
end sub
sub refreshDownloads()
    if m.mode = "downloads" and not m.video.visible and m.task = invalid
        request("/api/roku/downloads", "", "downloadsAuto")
    else if m.mode = "importStatus" and not m.video.visible and m.task = invalid
        request("/api/atualizacao", "", "refreshStatusAuto")
    end if
end sub
sub request(path as string, payload as string, kind as string)
    if m.task <> invalid
        m.message.text = "Aguarde a operação anterior."
        return
    end if
    m.task = CreateObject("roSGNode", "RequestTask")
    m.task.base = m.base : m.task.token = m.token : m.task.path = path : m.task.payload = payload
    m.pending = kind
    m.task.observeField("result", "response")
    if kind = "tempStarted" or kind = "tempNextStarted"
        m.message.text = "Solicitando o vídeo ao servidor…"
    else if kind <> "downloadsAuto" and kind <> "refreshStatusAuto"
        m.message.text = "Pantufando 🐾"
    end if
    m.requestClock.Mark()
    m.requestTimer.control = "start"
    m.task.control = "RUN"
end sub
sub verificarPedido()
    if m.task = invalid then return
    estado = LCase(m.task.state)
    if estado = "done" or estado = "stop" or m.requestClock.TotalMilliseconds() >= 35000 then response()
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
    request("/api/roku/catalogo?favoritos=" + favoritoParam() + "&pagina=" + m.page.toStr() + "&ordem=" + m.sort + "&genero=" + m.genre + "&tipo=" + m.tipo + "&ator=" + m.actor + "&streaming=" + m.streaming + "&saga=" + m.saga + "&busca=" + m.query, "", "catalog")
end sub
sub refreshStreamingFilter()
    if m.mode = "catalog" and m.streaming <> "" and m.grid.visible and m.task = invalid then m.page = 0 : loadCatalog()
end sub
sub detailSelected()
    if m.detailPanel.visible and not m.video.visible then chooseItem(m.detailButtons.buttonSelected)
end sub
sub selected()
    chooseItem(m.list.itemSelected)
end sub
sub chooseItem(i as integer)
    if i < 0 or i >= m.rows.count() then return
    r = m.rows[i]
    if m.mode = "menu"
        if r.action = "catalog" then m.favoritosAtivo = false : m.query = "" : m.page = 0 : loadCatalog()
        if r.action = "continueList" then request("/api/continuar?saga=" + m.saga, "", "continueList") : return
        if r.action = "favorites" then m.favoritosAtivo = true : m.query = "" : m.page = 0 : loadCatalog() : return
        if r.action = "search" then searchDialog()
        if r.action = "clearFilters"
            m.sort = "nome" : m.tipo = "" : m.genre = "" : m.actor = "" : m.streaming = ""
            m.genreName = "" : m.streamingName = "" : m.saga = "" : m.sagaName = "" : m.page = 0
            loadCatalog()
            return
        end if
        if r.action = "sort" then showSort()
        if r.action = "tipo" then showTipo()
        if r.action = "genre" then request("/api/roku/generos", "", "genres")
        if r.action = "sagaFilter" then request("/api/sagas", "", "sagas") : return
        if r.action = "streamingFilter" then request("/api/roku/streamings", "", "streamings")
        if r.action = "downloads" then request("/api/roku/downloads", "", "downloads")
        if r.action = "library" then request("/api/biblioteca", "", "library")
        if r.action = "refresh" then request("/api/atualizar-repositorio", "{}", "refresh")
        if r.action = "importStatus" then request("/api/atualizacao", "", "refreshStatus") : return
        if r.action = "credits" then showCredits()
    else if m.mode = "importStatus"
        if r.action = "refresh" then request("/api/atualizar-repositorio", "{}", "refresh")
    else if m.mode = "continueList"
        if r.data <> invalid
            m.returnGrid = {title:"CONTINUAR ASSISTINDO",rows:m.rows,index:i,mode:m.mode}
            m.item = r.data : m.selectedPage = invalid
            request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
        end if
    else if m.mode = "sorting"
        m.sort = r.action : m.page = 0 : loadCatalog()
    else if m.mode = "genres"
        m.genre = r.action : m.genreName = r.label : m.page = 0 : loadCatalog()
    else if m.mode = "tipos"
        m.tipo = r.action : m.page = 0 : loadCatalog()
    else if m.mode = "sagas"
        m.saga = r.action : m.sagaName = r.label : m.page = 0 : loadCatalog()
    else if m.mode = "streamings"
        m.streaming = r.action : m.streamingName = r.label : m.page = 0 : loadCatalog()
    else if m.mode = "catalog"
        if r.action = "more" then loadMore() : return
        if r.action = "older" then m.page = m.firstPage - 1 : loadCatalog() : return
        title = "CATÁLOGO"
        if m.favoritosAtivo then title = "FAVORITOS"
        m.returnGrid = {title:title,rows:m.rows,index:i,mode:m.mode}
        m.item = r.data
        m.selectedPage = r.page
        request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
    else if m.mode = "details" or m.mode = "titleMore"
        if r.action = "resume" then m.currentVideo = m.recentVideo : m.startFromZero = false : playVideo() : return
        if r.action = "restart" then m.currentVideo = m.recentVideo : m.startFromZero = true : playVideo() : return
        if r.action = "videos" or r.action = "streamVideos" then showTitleVideos() : return
        if r.action = "more" then showMoreActions(false) : return
        if r.action = "favorite"
            request("/api/favoritos", FormatJson({pagina:m.item.pagina,ativo:m.ficha.favorito <> true}), "favoriteChanged")
            return
        end if
        if r.action = "versions" then m.seasonVersions = m.ficha.versoes : m.versionsOrigin = "title" : showSeasonVersions() : return
        if r.action = "resumeStreaming" then iniciarRetomada(m.recentSource,m.recentHistory,"details",true) : return
        if r.action = "watchTemp" then m.tempOrigin = "details" : m.streamingExperimental = false : showTempVersions() : return
        if r.action = "streamTemp" or r.action = "streamPrimeiro"
            m.tempOrigin = "details" : m.streamingExperimental = true
            showTempVersions(r.action = "streamPrimeiro")
            return
        end if
        if r.action = "resumeTemp" then retomarComModo(m.recentSource,m.recentHistory,"details") : return
        if r.action = "subtitles" then buscarLegendasRoku(false) : return
        if r.action = "seasons" then showSeasonList() : return
        if r.action = "seasonEntry" then m.season = r.data : showSeasonDetail() : return
        if r.action = "episodeEntry" then m.episode = r.data : showEpisodeDetail() : return
    else if m.mode = "subtitleResults"
        if r.data <> invalid then request("/api/legendas/baixar", FormatJson({pagina:m.subtitleContext.pagina,nome:m.subtitleContext.nome,temporada:m.subtitleContext.temporada,episodio:m.subtitleContext.episodio,id:r.data.id}), "subtitleDownloaded")
    else if m.mode = "tempVersions"
        if r.data <> invalid
            m.preparandoFonte = r.data
            m.fallbackTentado = false
            m.tempResume = false
            payload={id:r.data.id,experimental:m.streamingExperimental,retomar:false}
            if m.tempEpisodeTarget <> invalid and r.data.pacote_episodios = true then payload.episodio_alvo=m.tempEpisodeTarget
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
        if r.action = "watch" then m.tempOrigin = m.versionsOrigin : m.streamingExperimental = false : m.preparandoFonte = m.selectedVersion : m.tempResume = false : request("/api/assistir/iniciar", FormatJson({id:m.selectedVersion.id,retomar:false}), "tempStarted") : return
        if r.action = "stream"
            m.tempOrigin = m.versionsOrigin : m.streamingExperimental = true : m.preparandoFonte = m.selectedVersion
            m.tempResume = false
            payload = {id:m.selectedVersion.id,experimental:true,retomar:false}
            if m.versionsOrigin = "episode" and m.selectedVersion.pacote_episodios = true then payload.episodio_alvo = [m.episode.temporada,m.episode.numero]
            request("/api/assistir/iniciar",FormatJson(payload),"tempStarted")
            return
        end if
        if r.action = "download" then request("/api/baixar", FormatJson({id:m.selectedVersion.id}), "titleAdded") : return
        if r.action = "manage" then m.download = m.selectedVersion.download : showTitleDownloadActions() : return
    else if m.mode = "episodeDetail" or m.mode = "episodeMore"
        if r.action = "more" then showMoreActions(true) : return
        if r.action = "epResumeStreaming" then iniciarRetomada(r.data,m.episodeResumeHistory,"episode",true) : return
        if r.action = "epSubtitles" then buscarLegendasRoku(true) : return
        if r.action = "epResume" then m.currentVideo = r.data : m.startFromZero = false : playVideo() : return
        if r.action = "epRestart" then m.currentVideo = r.data : m.startFromZero = true : playVideo() : return
        if r.action = "epVideos" then showEpisodeVideos() : return
        if r.action = "epVersions" then m.seasonVersions = m.episode.versoes : m.versionsOrigin = "episode" : showSeasonVersions() : return
        if r.action = "epTemp" then m.tempOrigin = "episode" : m.streamingExperimental = false : showEpisodeTempVersions() : return
        if r.action = "epExperimental" then m.tempOrigin = "episode" : m.streamingExperimental = true : showEpisodeTempVersions() : return
        if r.action = "epResumeTemp" then retomarComModo(r.data,m.episodeResumeHistory,"episode") : return
        if r.action = "epPlay" and r.data <> invalid then m.currentVideo = r.data : showTitlePlaybackActions() : return
        if r.action = "epWatch" and r.data <> invalid then m.streamingExperimental = false : m.tempResume = false : request("/api/assistir/iniciar", FormatJson({id:r.data.id,retomar:false}), "tempStarted") : return
        if r.action = "epStream" and r.data <> invalid then m.streamingExperimental = true : m.tempResume = false : request("/api/assistir/iniciar", FormatJson({id:r.data.id,experimental:true,retomar:false}), "tempStarted") : return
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
    if m.detailPanel.visible then return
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
    if m.task = invalid then return
    task = m.task : kind = m.pending
    m.task = invalid
    m.requestTimer.control = "stop"
    task.unobserveField("result")
    raw = task.result : code = task.status
    if code < 200 or code >= 300
        if kind = "subtitlePlay" then m.playSubtitles = [] : iniciarVideo() : return
        if raw = "" then raw = "O servidor demorou a responder. Tente novamente."
        if code > 0 then raw = "Erro " + code.toStr() + ": " + raw
        m.message.text = raw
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
        if rows.count() = 0 and m.favoritosAtivo then m.message.text = "Nenhum favorito. Abra um título no catálogo para favoritar."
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
    else if kind = "sagas"
        rows = [{label:"Todas as sagas",action:""}]
        for each saga in d : rows.push({label:saga.nome,action:saga.id,data:{imagem:saga.imagem}}) : end for
        m.mode = "sagas" : showGrid("SAGAS",rows)
        m.message.text = "OK: filtrar por saga  |  Voltar: menu"
    else if kind = "streamings"
        rows = [{label:"Todos os streamings",action:""}]
        for each provider in d : rows.push({label:provider.nome,action:provider.id}) : end for
        m.mode = "streamings" : showList("STREAMING | ORIGINAIS", rows)
    else if kind = "favoriteChanged"
        if m.mode <> "details" or d = invalid then return
        m.ficha.favorito = d.favorito
        foco = m.detailButtons.buttonFocused
        showDetails()
        if foco >= 0 and foco < m.rows.count() then m.detailButtons.focusButton = foco
        if d.favorito then m.message.text = "Adicionado aos favoritos." else m.message.text = "Removido dos favoritos."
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
        if m.streamingExperimental then m.message.text = "Preparando para assistir." else m.message.text = "Baixando temporariamente; a reprodução começa após 100%."
        m.tempTimer.control = "stop" : m.tempTimer.duration = 2 : m.tempTimer.control = "start" : pollTemp()
    else if kind = "tempNextStarted"
        m.mode = "tempPreparing" : showList("PREPARANDO PRÓXIMO EPISÓDIO",[{label:"Cancelar",action:"cancel"}])
        m.tempTimer.control = "stop" : m.tempTimer.duration = 2 : m.tempTimer.control = "start" : pollTemp()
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
    else if kind = "refreshStatus" or kind = "refreshStatusAuto"
        if kind = "refreshStatusAuto" and m.mode <> "importStatus" then return
        fontes = [{id:"planeta",nome:"Planeta"}, {id:"baixe",nome:"BaixeTorrent"}, {id:"anime",nome:"AnimesTorrents"}, {id:"torrenthd",nome:"Torrent Filmes HD"}, {id:"filmeflix",nome:"FilmeFlix"}, {id:"animefire",nome:"AnimeFire"}, {id:"redecanais",nome:"RedeCanais"}]
        rows.push({label:"Buscar novos títulos",action:"refresh"})
        for each fonte in fontes
            msg = "Aguardando servidor"
            if d <> invalid
                st = d[fonte.id]
                if st <> invalid
                    if st.mensagem <> invalid then msg = st.mensagem
                end if
            end if
            rows.push({label:fonte.nome + ": " + msg,action:"status",data:fonte.id})
        end for
        if m.mode = "importStatus" and m.list.content <> invalid and m.rows.count() = rows.count()
            for idx = 0 to rows.count()-1
                node = m.list.content.getChild(idx)
                node.title = rows[idx].label
            end for
            m.rows = rows
        else
            m.mode = "importStatus" : showList("ESTADO DAS IMPORTACOES", rows)
        end if
        m.message.text = "Atualizacao automatica a cada 15 s | Voltar: menu"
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
function videoComHistorico(video as object, history as dynamic) as object
    copia = CreateObject("roAssociativeArray")
    copia.append(video)
    copia.historico = history
    return copia
end function
sub showDetails()
    if m.fichaNeedsRefresh = true and m.task = invalid
        m.fichaNeedsRefresh = false
        request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
        return
    end if
    m.mode = "details" : m.recentVideo = invalid : m.recentSource = invalid : m.recentHistory = invalid : latest = invalid
    if m.ficha.historico <> invalid
        if m.ficha.historico.count() > 0 then latest = m.ficha.historico[0]
    end if
    if latest <> invalid and latest.historico <> invalid and latest.historico.posicao <= 3 then latest = invalid
    temTemporadas = m.ficha.tipo_obra = "tv"
    if m.ficha.temporadas <> invalid and m.ficha.tipo_obra <> "movie" then temTemporadas = temTemporadas or m.ficha.temporadas.count() > 0
    if m.ficha.videos <> invalid
        for each v in m.ficha.videos
            if latest <> invalid
                if v.id = latest.id then m.recentVideo = v : exit for
            end if
            if not temTemporadas and m.recentVideo = invalid then m.recentVideo = v
        end for
    end if
    if temTemporadas and m.recentVideo = invalid and m.ficha.episodios_ficha <> invalid
        for each ep in m.ficha.episodios_ficha
            alvo = latest = invalid and ep.temporada = 1 and ep.numero = 1
            if latest <> invalid and ep.historico <> invalid then alvo = ep.historico.atualizado = latest.historico.atualizado
            if alvo
                if ep.videos <> invalid and ep.videos.count() > 0 then m.recentVideo = ep.videos[0]
                exit for
            end if
        end for
    end if
    m.recentHistory = latest
    if latest <> invalid
        for each v in m.ficha.versoes
            if v.hash = latest.hash and v.hash <> "" then m.recentSource = v : exit for
        end for
    end if
    rows = []
    if m.recentVideo <> invalid
        if latest <> invalid then m.recentVideo = videoComHistorico(m.recentVideo,latest.historico)
        if m.recentVideo.historico <> invalid and m.recentVideo.historico.posicao > 3
            rows.push({label:"Continuar",action:"resume"})
        else
            rows.push({label:"Assistir",action:"restart"})
        end if
    else if m.recentSource <> invalid
        rows.push({label:"Continuar",action:"resumeStreaming"})
    else if m.ficha.versoes.count() > 0
        acao = "streamTemp"
        if temTemporadas then acao = "streamPrimeiro"
        rows.push({label:"Assistir",action:acao})
    end if
    tipo = "FILME"
    if temTemporadas
        tipo = "SÉRIE"
        rows.push({label:"Temporadas",action:"seasons"})
    end if
    rotuloFavorito = "Favoritar"
    if m.ficha.favorito = true then rotuloFavorito = "Remover favorito"
    rows.push({label:rotuloFavorito,action:"favorite"})
    rows.push({label:"Mais opções",action:"more"})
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
    if m.ficha.videos <> invalid and m.ficha.videos.count() > 0 then status = "Vídeo disponível no PC"
    if latest <> invalid and latest.historico <> invalid and latest.historico.posicao > 0
        salvo = "Parou em " + int(latest.historico.posicao / 60).toStr() + " min"
        if latest.episodio <> invalid and latest.episodio <> "" then salvo = latest.episodio + " · " + salvo
        status = salvo + "  |  " + status
    end if
    capa = m.item.imagem : descricao = "Pantufando 🐾" : meta = ""
    if m.metadata.estado = "pronto"
        if m.metadata.imagem <> invalid and m.metadata.imagem <> "" then capa = m.metadata.imagem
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
    padraoAno = CreateObject("roRegex", "\s*\((?:19|20)[0-9]{2}\)\s*$", "")
    titulo = padraoAno.Replace(m.item.nome,"")
    ampla = m.metadata.imagem_fundo <> invalid and m.metadata.imagem_fundo <> ""
    if ampla then capa = m.metadata.imagem_fundo
    showDetailPanel(titulo,tipo,capa,meta,descricao,status,rows,ampla)
end sub
sub showDetailPanel(title as string, kind as string, art as dynamic, meta as string, description as dynamic, status as string, rows as object, ampla = true as boolean)
    m.top.findNode("header").visible = false
    m.detailPanel.findNode("detailTitle").text = title
    m.detailPanel.findNode("detailKind").text = kind
    m.detailPanel.findNode("detailMeta").text = meta
    m.detailPanel.findNode("detailStatus").text = status
    if description = invalid or description = "" then description = "Sinopse indisponível."
    m.synopsis.text = description
    if art = invalid then art = ""
    foto = m.detailPanel.findNode("frostArtImage")
    if ampla
        foto.translation = [0,0] : foto.width = 1160
    else
        foto.translation = [400,0] : foto.width = 760
    end if
    foto.uri = art
    m.poster.visible = false : m.list.visible = false : m.grid.visible = false
    labels = []
    for each row in rows : labels.push(row.label) : end for
    m.rows = rows
    labelsKey = FormatJson(labels)
    if m.detailLabelsKey <> labelsKey
        m.detailLabelsKey = labelsKey
        m.detailButtons.buttons = labels
    end if
    if not m.detailPanel.visible
        m.detailPanel.visible = true
        m.detailButtons.setFocus(true)
        m.detailButtons.focusButton = 0
    end if
    m.message.text = "OK: selecionar  |  Voltar: anterior"
end sub
sub showMoreActions(episodio as boolean)
    rows = []
    if episodio
        if m.episodeRecentVideo = invalid and m.episodeResumeHistory <> invalid and m.episodeRecentSource <> invalid
            if m.episodeResumeHistory.historico.modo_reproducao = "assistir" then rows.push({label:"Continuar no modo anterior",action:"epResumeTemp",data:m.episodeRecentSource})
        end if
        if m.episode.versoes.count() > 0
            rows.push({label:"Escolher fonte",action:"epExperimental"})
            rows.push({label:"Assistir após baixar 100%",action:"epTemp"})
            rows.push({label:"Fontes e downloads",action:"epVersions"})
        end if
        if m.episodeRecentVideo <> invalid
            if m.episodeRecentVideo.historico <> invalid and m.episodeRecentVideo.historico.posicao > 3 then rows.push({label:"Começar do zero",action:"epRestart",data:m.episodeRecentVideo})
            rows.push({label:"Vídeos baixados",action:"epVideos"})
        end if
        rows.push({label:"Buscar legendas PT-BR",action:"epSubtitles"})
        m.mode = "episodeMore"
    else
        if m.recentVideo = invalid and m.recentSource <> invalid and m.recentHistory.historico.modo_reproducao = "assistir" then rows.push({label:"Continuar no modo anterior",action:"resumeTemp"})
        if m.ficha.versoes.count() > 0
            rows.push({label:"Escolher fonte",action:"streamTemp"})
            rows.push({label:"Assistir após baixar 100%",action:"watchTemp"})
            rows.push({label:"Fontes e downloads",action:"versions"})
        end if
        if m.recentVideo <> invalid
            if m.recentVideo.historico <> invalid and m.recentVideo.historico.posicao > 3 then rows.push({label:"Começar do zero",action:"restart"})
        end if
        if m.ficha.videos <> invalid and m.ficha.videos.count() > 0 then rows.push({label:"Vídeos baixados",action:"videos"})
        rows.push({label:"Buscar legendas PT-BR",action:"subtitles"})
        m.mode = "titleMore"
    end if
    showList("MAIS OPÇÕES",rows)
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
function coordenadasFonte(v as object) as object
    t = v.temporada : e = v.numero
    if v.pacote_episodios = true
        if t = invalid or t <= 0 then t = 999
        return [t,9999]
    end if
    if t <> invalid and e <> invalid and e > 0 then return [t,e]
    if v.episodio <> invalid and v.episodio <> ""
        regex = CreateObject("roRegex", "(?:S|T)([0-9]{1,2})[ ._-]*E([0-9]{1,3})", "i")
        partes = regex.Match(v.episodio)
        if partes.count() = 3 then return [Val(partes[1]),Val(partes[2])]
    end if
    if t <> invalid and t > 0 then return [t,9999]
    return [999,9999]
end function
function linhaFonte(v as object, alvo as dynamic) as object
    coord = coordenadasFonte(v)
    if alvo <> invalid and v.pacote_episodios = true then coord = alvo
    episodio = v.episodio
    if episodio = invalid then episodio = ""
    if coord[0] < 999
        episodio = "Temporada " + coord[0].toStr()
        if coord[1] < 9999 then episodio = episodio + " · Episódio " + coord[1].toStr()
    end if
    label = nomeFonte(v)
    if episodio <> "" then label = episodio + " | " + label
    label = label + " | " + v.idioma + " " + v.qualidade
    label = label + " | Formato: " + formatoFonte(v)
    grupo = 1
    if v.direto = true then grupo = 0
    return {label:label,data:v,chaveEp:coord[0]*10000+coord[1],grupoOrdenacao:grupo}
end function
sub showTempVersions(primeiro = false as boolean)
    rows = [] : m.tempEpisodeTarget = invalid
    versoes = m.ficha.versoes
    titulo = "ASSISTIR | ESCOLHA A FONTE"
    if m.tempOrigin = "episode"
        versoes = m.episode.versoes
        m.tempEpisodeTarget = [m.episode.temporada,m.episode.numero]
    else if primeiro
        m.tempEpisodeTarget = [1,1]
        versoes = []
        if m.ficha.episodios_ficha <> invalid
            for each ep in m.ficha.episodios_ficha
                if ep.temporada = 1 and ep.numero = 1
                    if ep.versoes <> invalid then versoes = ep.versoes
                    exit for
                end if
            end for
        end if
        if versoes.count() = 0
            for each v in m.ficha.versoes
                coord = coordenadasFonte(v)
                if coord[0] = 1 and (coord[1] = 1 or v.pacote_episodios = true) then versoes.push(v)
            end for
        end if
    end if
    if m.tempEpisodeTarget <> invalid then titulo = "TEMPORADA " + m.tempEpisodeTarget[0].toStr() + " · EPISÓDIO " + m.tempEpisodeTarget[1].toStr()
    for each v in versoes
        rows.push(linhaFonte(v,m.tempEpisodeTarget))
    end for
    if rows.count() = 0 then rows.push({label:"Nenhuma fonte disponível",chaveEp:9999999,grupoOrdenacao:2})
    rows.sortBy("grupoOrdenacao") : rows.sortBy("chaveEp")
    m.mode = "tempVersions" : showList(titulo,rows)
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
        showList("ESCOLHA COMO CONTINUAR",[{label:"Continuar",action:"streaming"},{label:"Assistir (baixar primeiro)",action:"assistir"}])
    end if
end sub
sub iniciarRetomada(fonte as object, historia as object, origem as string, experimental as boolean)
    m.tempOrigin = origem : m.streamingExperimental = experimental
    m.preparandoFonte = fonte : m.fallbackTentado = false
    m.tempResume = true
    payload = {id:fonte.id,experimental:experimental,retomar:true}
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
    if m.tempSession = invalid then return
    if m.tempTask <> invalid
        tempRequestState()
        return
    end if
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/assistir/status"
    t.timeoutMs = 8000
    t.payload = FormatJson({sessao:m.tempSession,manter:m.video.visible})
    m.tempTask = t : m.tempTaskSession = m.tempSession
    t.observeField("state", "tempRequestState")
    t.control = "RUN"
end sub
sub tempRequestState()
    if m.tempTask = invalid then return
    state = LCase(m.tempTask.state)
    if state = "done" or state = "stop" then tempStatusDone()
end sub
sub tempStatusDone()
    task = m.tempTask : taskSession = m.tempTaskSession : m.tempTask = invalid
    task.unobserveField("state")
    if m.tempSession = invalid or taskSession <> m.tempSession then return
    raw = task.result : code = task.status
    if code = 404 or code = 400
        msg = "A preparação foi encerrada. Selecione a fonte novamente."
        stopTemp() : returnTempOrigin() : m.message.text = msg : return
    end if
    if code <> 200 then m.message.text = "Não foi possível consultar o download temporário." : return
    d = ParseJson(raw)
    if d = invalid then return
    ' Em Roku antiga ou com servidor anterior, status completo ainda renova a sessão.
    ' Durante a reprodução, deixe o próprio player sinalizar falhas de mídia.
    if m.video.visible then return
    if d.estado = "erro"
        if tentarOutraFonte() then return
        msg = d.mensagem : stopTemp() : returnTempOrigin() : m.message.text = msg : return
    end if
    if d.estado = "pronto" and m.mode = "tempPreparing" and d.videos <> invalid and d.videos.count() > 0
        m.tempTimer.control = "stop" : m.tempTimer.duration = 10 : m.tempTimer.control = "start"
        m.tempProximo = d.proximo_episodio : m.tempAnterior = d.episodio_anterior : m.tempListaVideos = d.videos
        if d.videos_disponiveis <> invalid then m.tempListaVideos = d.videos_disponiveis
        if d.videos.count() = 1
            m.currentVideo = d.videos[0] : m.startFromZero = m.tempResume <> true : m.mode = "tempPlaying" : playVideo()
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
                    payload = {id:alternativa.id,experimental:m.streamingExperimental,retomar:m.tempResume}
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
    if not m.hlsInicioPendente and m.currentVideo <> invalid and m.video.duration > 0
        payload.id = m.currentVideo.id : payload.posicao = m.video.position : payload.duracao = m.video.duration
    end if
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/assistir/parar" : t.payload = FormatJson(payload)
    m.tempStopTask = t : t.control = "RUN" : m.tempSession = invalid
end sub
sub returnTempOrigin()
    if m.tempOrigin = "episode"
        showEpisodeDetail()
    else if m.tempOrigin = "season"
        showSeasonDetail()
    else
        showDetails()
    end if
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
    if m.mode <> "tempVersions" and m.mode <> "seasonVersions" then m.seedsTimer.control = "stop" : return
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
    if (m.mode <> "tempVersions" and m.mode <> "seasonVersions") or m.item.pagina <> page then return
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
        grupo = 2
        if row.grupoOrdenacao <> invalid then grupo = row.grupoOrdenacao
        ep = 9999999
        if row.chaveEp <> invalid then ep = row.chaveEp
        seeds = row.seedsOrdenacao
        if seeds > 999999998 then seeds = 999999998
        row.ordemFonte = Right("0000000" + ep.toStr(),7) + grupo.toStr() + Right("000000000" + (999999998-seeds).toStr(),9) + Right("0000000" + row.ordemOriginal.toStr(),7)
        ordenadas.push(row)
    end for
    ordenadas.sortBy("ordemFonte")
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
            if ep.temporada = m.season
                label = "EP " + ep.numero.toStr() + " · " + ep.nome
                if ep.videos <> invalid and ep.videos.count() > 0 then label = label + " · Baixado"
                if ep.historico <> invalid and ep.historico.posicao > 0 then label = label + " · " + int(ep.historico.posicao / 60).toStr() + " min assistidos"
                rows.push({label:label,action:"episodeEntry",data:ep})
            end if
        end for
    end if
    if versions.count() > 0 then rows.push({label:"Fontes e downloads da temporada",action:"seasonVersions",data:versions})
    if rows.count() = 0 then rows.push({label:"Nenhum episódio identificado"})
    m.mode = "seasonDetail" : showList("TEMPORADA " + m.season.toStr(),rows)
end sub
sub showSeasonVersions()
    rows = []
    alvo = invalid
    if m.versionsOrigin = "episode" then alvo = [m.episode.temporada,m.episode.numero]
    for each v in m.seasonVersions
        rows.push(linhaFonte(v,alvo))
    end for
    rows.sortBy("grupoOrdenacao") : rows.sortBy("chaveEp")
    title = "FONTES E DOWNLOADS"
    if m.versionsOrigin = "season" then title = "FONTES DA TEMPORADA"
    m.mode = "seasonVersions" : showList(title,rows)
    iniciarSeeds()
end sub
sub showSeasonVersionActions()
    rows = [{label:"Assistir",action:"stream"},{label:"Assistir após baixar 100%",action:"watch"}]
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
    if recent <> invalid and ep.historico <> invalid then recent = videoComHistorico(recent,ep.historico)
    m.episodeRecentSource = recentSource : m.episodeRecentVideo = recent
    if recent <> invalid
        if recent.historico <> invalid and recent.historico.posicao > 3
            rows.push({label:"Continuar",action:"epResume",data:recent})
        else
            rows.push({label:"Assistir",action:"epRestart",data:recent})
        end if
    else if recentSource <> invalid
        rows.push({label:"Continuar",action:"epResumeStreaming",data:recentSource})
    else if ep.versoes.count() > 0
        rows.push({label:"Assistir",action:"epExperimental"})
    end if
    rows.push({label:"Mais opções",action:"more"})
    m.mode = "episodeDetail"
    estado = "Ainda não baixado"
    for each fonte in ep.versoes
        if fonte.download <> invalid then estado = estadoDownload(fonte.download) + " · " + int(fonte.download.progress*100).toStr() + "%" : exit for
    end for
    if recent <> invalid then estado = "Vídeo disponível no PC"
    if ep.historico <> invalid and ep.historico.posicao > 0 then estado = "Parou em " + int(ep.historico.posicao / 60).toStr() + " min  |  " + estado
    showDetailPanel(ep.nome,"EPISÓDIO",ep.imagem,"Temporada " + ep.temporada.toStr() + "  ·  Episódio " + ep.numero.toStr(),ep.sinopse,estado,rows)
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
    m.friendsPlayback = false : m.friendsCue = invalid
    if v.titulo <> invalid
        tituloFriends = CreateObject("roRegex", "^friends(\s*\(1994\))?$", "i")
        m.friendsPlayback = tituloFriends.IsMatch(v.titulo.Trim())
    end if
    if m.friendsPlayback then m.friendsCue = marcaCreditosFriends(v)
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
    node.playStart = 0
    if not m.startFromZero and v.historico <> invalid and v.historico.posicao > 3 then node.playStart = v.historico.posicao
    m.startFromZero = false
    node.live = false
    m.hlsInicioTentativas = 0
    m.hlsReabertura = invalid
    m.experimentalPausePosition = invalid : m.experimentalResumePosition = invalid
    m.video.visible = true : m.top.setFocus(true)
    if v.hls = true and v.url <> invalid then abrirHls(node,node.playStart) else iniciarNoVideo(node)
    procurarProximoEpisodio(v)
end sub

sub iniciarNoVideo(node as object)
    m.video.notificationInterval = 5
    if m.friendsCue <> invalid or m.hlsInicioPendente then m.video.notificationInterval = 1
    m.fastForwardArmed = false : m.rewindArmed = false
    m.lastPosition = 0 : m.firstProgressSaved = false
    m.video.content = node
    if m.currentVideo.hls = true then m.video.seek = node.playStart
    m.video.control = "play"
end sub

sub abrirHls(node as object, destino as float)
    node.playStart = destino
    node.url = m.base + m.currentVideo.url + "?inicio=" + Str(destino).Trim()
    m.hlsInicioPendente = destino = 0
    iniciarNoVideo(node)
end sub

sub reabrirHls(destino as float)
    if m.hlsReabertura <> invalid or m.video.content = invalid then return
    m.hlsReabertura = destino
    m.video.control = "stop"
end sub

sub buscarPosicaoVideo(destino as float)
    if destino <= 0 and m.currentVideo.hls = true and m.currentVideo.url <> invalid
        m.hlsInicioTentativas = 0
        reabrirHls(0)
    else
        m.video.seek = destino
    end if
end sub

function marcaCreditosFriends(v as object) as dynamic
    texto = ""
    if v.episodio <> invalid then texto = v.episodio
    if v.arquivo <> invalid then texto = texto + " " + v.arquivo
    padrao = CreateObject("roRegex", "(?:s|t)([0-9]{1,2})[ ._-]*e([0-9]{1,3})", "i")
    partes = padrao.Match(texto)
    if partes.count() < 3 then return invalid
    if m.friendsCredits = invalid
        dados = ParseJson(ReadAsciiFile("pkg:/data/friends-creditos.json"))
        if dados = invalid then return invalid
        m.friendsCredits = dados.creditos_ms
    end if
    chave = Int(Val(partes[1])).toStr() + "x" + Int(Val(partes[2])).toStr()
    return m.friendsCredits[chave]
end function

sub procurarProximoEpisodio(v as object)
    if v.pagina = invalid or v.pagina = "" then return
    if m.tempSession <> invalid
        if m.tempProximo <> invalid then m.nextVideo = {tempNext:true,direcao:1}
        if m.tempAnterior <> invalid then m.anteriorVideo = {tempNext:true,direcao:-1}
    end if
    if m.nextTask <> invalid then m.nextTask.unobserveField("result")
    if m.tempSession <> invalid
        if m.ficha <> invalid then encontrarProximoEpisodio(m.ficha)
        if not m.friendsPlayback or m.nextVideo <> invalid then return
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
        m.currentVideo = proximo.tempVideo : m.startFromZero = true : playVideo() : return
    end if
    if proximo.tempSource <> invalid and m.tempSession <> invalid
        m.preparandoFonte = proximo.tempSource
        m.fallbackTentado = false
        m.tempResume = false
        payload={id:proximo.tempSource.id,experimental:m.streamingExperimental,retomar:false}
        if proximo.tempSource.pacote_episodios = true then payload.episodio_alvo=[proximo.temporada,proximo.numero]
        saveProgress() : stopTemp() : m.nextButton.visible = false : m.video.control = "stop" : m.video.visible = false
        m.tempOrigin = "details" : request("/api/assistir/iniciar",FormatJson(payload),"tempStarted") : return
    end if
    if proximo.tempNext = true and m.tempSession <> invalid
        m.tempResume = false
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
    if m.hlsInicioPendente
        if not m.video.visible or m.video.state <> "playing" then return
        posicao = m.video.position
        if posicao = invalid or posicao < 0 then return
        if posicao <= 1.25
            m.hlsInicioPendente = false
            if m.friendsCue = invalid then m.video.notificationInterval = 5
        else if m.hlsReabertura = invalid
            if m.hlsInicioTentativas >= 2
                wasTemp = m.tempSession <> invalid
                stopTemp()
                m.video.control = "stop" : m.video.visible = false : m.nextButton.visible = false
                m.hlsInicioPendente = false
                if wasTemp then returnTempOrigin() else if m.detailPanel.visible then m.detailButtons.setFocus(true) else m.list.setFocus(true)
                m.message.text = "A Roku não conseguiu iniciar em 00:00. Tente abrir a fonte novamente."
                return
            end if
            m.hlsInicioTentativas = m.hlsInicioTentativas + 1
            reabrirHls(0)
        end if
        return
    end if
    if m.experimentalResumePosition <> invalid and m.video.state = "playing"
        posicao = m.video.position
        if posicao <> invalid
            decorrido = m.hlsRetomadaRelogio.TotalMilliseconds() / 1000.0
            destino = m.experimentalResumePosition
            if posicao < destino - 8 or posicao > destino + decorrido + 8
                m.experimentalResumePosition = invalid
                reabrirHls(destino)
                return
            end if
        end if
        if m.hlsRetomadaRelogio.TotalMilliseconds() >= 12000 then m.experimentalResumePosition = invalid
    end if
    if m.friendsCue <> invalid and m.nextVideo <> invalid and m.video.visible and m.video.state = "playing"
        inicio = m.friendsCue[0] / 1000.0 : fim = m.friendsCue[1] / 1000.0
        duracao = m.video.duration
        if m.currentVideo.hls = true then duracao = m.currentVideo.duracao_total
        ' Preserve cenas no encerramento e edições com duração diferente da marcação.
        if duracao <> invalid and m.video.position >= inicio
            if Abs(duracao - fim) <= 2 and duracao - inicio <= 15 and inicio < duracao
                navegarEpisodio(1)
                return
            end if
        end if
    end if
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
    if m.hlsInicioPendente or m.currentVideo = invalid or m.video.duration <= 0 then return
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
    if m.video.state = "stopped" and m.hlsReabertura <> invalid
        destino = m.hlsReabertura
        m.hlsReabertura = invalid
        if m.video.visible and m.currentVideo <> invalid
            node = CreateObject("roSGNode","ContentNode")
            anterior = m.video.content
            node.title = anterior.title : node.streamformat = "hls" : node.live = false
            node.HttpHeaders = anterior.HttpHeaders : node.SubtitleTracks = anterior.SubtitleTracks
            abrirHls(node,destino)
        end if
        return
    end if
    if m.video.state = "paused"
        if m.tempSession <> invalid and m.streamingExperimental and m.currentVideo <> invalid
            if m.currentVideo.hls = true and m.video.position <> invalid then m.experimentalPausePosition = m.video.position
        end if
        saveProgress()
        pollTemp()
    end if
    if m.video.state = "error"
        if m.experimentalResumePosition <> invalid and m.video.visible and m.currentVideo <> invalid and m.currentVideo.url <> invalid
            destino = m.experimentalResumePosition
            m.experimentalResumePosition = invalid
            reabrirHls(destino)
            return
        end if
        m.nextButton.visible = false
        wasTemp = m.tempSession <> invalid
        stopTemp() : m.video.visible = false : m.list.setFocus(true)
        if wasTemp then returnTempOrigin() else if m.detailPanel.visible then m.detailButtons.setFocus(true)
        m.message.text = "Não foi possível reproduzir este formato no Roku. Confira o arquivo ou converta pelo catálogo."
    else if m.video.state = "finished"
        if m.friendsPlayback and m.video.visible and m.nextVideo <> invalid then nextEpisodeSelected() : return
        if m.nextVideo <> invalid and m.nextVideo.tempNext = true and m.tempSession <> invalid then nextEpisodeSelected() : return
        m.nextButton.visible = false
        wasTemp = m.tempSession <> invalid
        saveProgress() : stopTemp() : m.video.visible = false : m.list.setFocus(true)
        if wasTemp then returnTempOrigin() else if m.detailPanel.visible then m.detailButtons.setFocus(true)
    end if
end sub
function onKeyEvent(key as string, press as boolean) as boolean
    if not press then return false
    if m.detailPanel.visible and not m.video.visible and (key = "left" or key = "right")
        indice = m.detailButtons.buttonFocused
        if key = "left" and indice > 0 then m.detailButtons.focusButton = indice - 1
        if key = "right" and indice < m.rows.count() - 1 then m.detailButtons.focusButton = indice + 1
        return true
    end if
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
        buscarPosicaoVideo(destino)
        return true
    end if
    if m.video.visible and m.nextButton.hasFocus() and (key = "up" or key = "back")
        m.top.setFocus(true)
        return true
    end if
    if m.video.visible and m.currentVideo <> invalid and not m.nextButton.hasFocus()
        if key = "play" or key = "OK"
            if m.video.state = "paused"
                m.experimentalResumePosition = m.experimentalPausePosition
                m.experimentalPausePosition = invalid
                m.hlsRetomadaRelogio.Mark()
                pollTemp()
                m.video.control = "resume"
            else
                m.video.control = "pause"
            end if
            return true
        end if
        if key = "left" or key = "right" or key = "rewind" or key = "fastforward"
            destino=m.video.position
            if key = "left" or key = "rewind" then destino=destino-10 else destino=destino+10
            if destino < 0 then destino=0
            buscarPosicaoVideo(destino)
            return true
        end if
    end if
    if key = "options" and m.mode = "catalog" and m.grid.visible
        showMenu()
        return true
    end if
    if key = "back"
        if m.video.visible
            m.hlsReabertura = invalid
            wasTemp = m.tempSession <> invalid
            m.nextButton.visible = false
            saveProgress() : stopTemp() : m.video.control = "stop" : m.video.visible = false : m.list.setFocus(true)
            if wasTemp
                returnTempOrigin()
            else if m.detailPanel.visible
                m.detailButtons.setFocus(true)
            end if
        else if m.mode = "tempPreparing" or m.mode = "tempVideos" or m.mode = "tempVideoActions"
            stopTemp() : returnTempOrigin()
        else if m.mode = "subtitleResults"
            if m.subtitleContext.episodio > 0 then showEpisodeDetail() else showDetails()
        else if m.mode = "tempVersions"
            returnTempOrigin()
        else if m.mode = "resumeMode"
            if m.resumeOrigin = "episode" then showEpisodeDetail() else showDetails()
        else if m.mode = "menu"
            return false
        else if m.mode = "titlePlaybackActions"
            showTitleVideos()
        else if m.mode = "titleDownloadActions"
            showSeasonVersionActions()
        else if m.mode = "titleVideos"
            showDetails()
        else if m.mode = "seasonVersionActions"
            showSeasonVersions()
        else if m.mode = "seasonVersions"
            if m.versionsOrigin = "episode"
                showEpisodeDetail()
            else if m.versionsOrigin = "title"
                showDetails()
            else
                showSeasonDetail()
            end if
        else if m.mode = "seasonDetail"
            showSeasonList()
        else if m.mode = "seasons"
            showDetails()
        else if m.mode = "titleMore"
            showDetails()
        else if m.mode = "episodeMore"
            showEpisodeDetail()
        else if m.mode = "episodeDetail"
            if m.season <> invalid then showSeasonDetail() else showDetails()
        else if m.mode = "episodeVideos"
            showEpisodeDetail()
        else if m.mode = "episodePlaybackActions"
            showEpisodeVideos()
        else if m.mode = "versions" or m.mode = "cast" or m.mode = "episodes"
            showDetails()
        else if m.mode = "details"
            if m.returnGrid <> invalid and m.returnGrid.title = "FAVORITOS" and m.ficha.favorito = false
                m.returnGrid = invalid
                loadCatalog()
            else if m.returnGrid <> invalid
                m.mode = m.returnGrid.mode
                showGrid(m.returnGrid.title,m.returnGrid.rows,m.returnGrid.index)
            else
                loadCatalog()
            end if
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
