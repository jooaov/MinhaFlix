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
    m.tempSession = invalid : m.tempTask = invalid
    m.list.observeField("itemSelected", "selected")
    m.list.observeField("itemFocused", "focused")
    m.video.observeField("state", "videoState")
    m.video.observeField("position", "videoPosition")
    m.video.notificationInterval = 15
    m.actor = "" : m.page = 0 : m.query = "" : m.sort = "nome" : m.genre = "" : m.mode = "menu" : m.lastPosition = 0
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
        if row.data <> invalid
            c.shortDescriptionLine2 = row.data.fonte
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
    m.pageTask.path = "/api/roku/catalogo?favoritos=" + favoritoParam() + "&pagina=" + (m.page+1).toStr() + "&ordem=" + m.sort + "&genero=" + m.genre + "&ator=" + m.actor + "&busca=" + m.query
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
    showList("DRAQUINAFLIX", [{label:"Catálogo", action:"catalog"}, {label:"Favoritos", action:"favorites"}, {label:"Continuar assistindo", action:"continueList"}, {label:"Buscar título", action:"search"}, {label:"Ordenar catálogo", action:"sort"}, {label:"Filtrar por gênero", action:"genre"}, {label:"Downloads", action:"downloads"}, {label:"Assistir / continuar assistindo", action:"library"}, {label:"Atualizar repositório", action:"refresh"}, {label:"Sobre / créditos TMDB", action:"credits"}])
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
    request("/api/roku/catalogo?favoritos=" + favoritoParam() + "&pagina=" + m.page.toStr() + "&ordem=" + m.sort + "&genero=" + m.genre + "&ator=" + m.actor + "&busca=" + m.query, "", "catalog")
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
        if r.action = "genre" then request("/api/roku/generos", "", "genres")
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
        m.sort = r.action : m.page = 0 : m.query = "" : loadCatalog()
    else if m.mode = "genres"
        m.genre = r.action : m.page = 0 : m.query = "" : loadCatalog()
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
        if r.action = "watchTemp" then showTempVersions() : return
        if r.action = "cast" then showCast() : return
        if r.action = "subtitles" then buscarLegendasRoku(false) : return
        if r.action = "episodes" then showEpisodes() : return
        if r.action = "review" then request("/api/revisar-titulo", FormatJson({pagina:m.item.pagina}), "review") : return
        if r.action = "seasonEntry" then m.season = r.data : showSeasonDetail() : return
        if r.action = "episodeEntry" then m.episode = r.data : showEpisodeDetail() : return
    else if m.mode = "subtitleResults"
        if r.data <> invalid then request("/api/legendas/baixar", FormatJson({pagina:m.subtitleContext.pagina,nome:m.subtitleContext.nome,temporada:m.subtitleContext.temporada,episodio:m.subtitleContext.episodio,id:r.data.id}), "subtitleDownloaded")
    else if m.mode = "tempVersions"
        if r.data <> invalid then request("/api/assistir/iniciar", FormatJson({id:r.data.id}), "tempStarted")
    else if m.mode = "tempVideos"
        if r.data <> invalid then m.currentVideo = r.data : showTempPlaybackActions()
    else if m.mode = "tempVideoActions"
        if r.action = "captionPlus" then m.captionShift = m.captionShift + 1 : showTempPlaybackActions() : return
        if r.action = "captionMinus" then m.captionShift = m.captionShift - 1 : showTempPlaybackActions() : return
        m.startFromZero = r.action = "restart" : playVideo()
    else if m.mode = "tempPreparing"
        if r.action = "cancel" then stopTemp() : showDetails()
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
        if r.action = "seasonVersions" then m.seasonVersions = r.data : showSeasonVersions() : return
        if r.action = "episodeEntry" then m.episode = r.data : showEpisodeDetail() : return
    else if m.mode = "seasonVersions"
        if r.data <> invalid then m.selectedVersion = r.data : showSeasonVersionActions()
    else if m.mode = "seasonVersionActions"
        if r.action = "watch" then request("/api/assistir/iniciar", FormatJson({id:m.selectedVersion.id}), "tempStarted") : return
        if r.action = "download" then request("/api/baixar", FormatJson({id:m.selectedVersion.id}), "titleAdded") : return
        if r.action = "manage" then m.download = m.selectedVersion.download : showTitleDownloadActions() : return
    else if m.mode = "episodeDetail"
        if r.action = "epSubtitles" then buscarLegendasRoku(true) : return
        if r.action = "epPlay" and r.data <> invalid then m.currentVideo = r.data : showTitlePlaybackActions() : return
        if r.action = "epWatch" and r.data <> invalid then request("/api/assistir/iniciar", FormatJson({id:r.data.id}), "tempStarted") : return
        if r.action = "epDownload" and r.data <> invalid then request("/api/baixar", FormatJson({id:r.data.id}), "titleAdded") : return
        if r.action = "epManage" and r.data <> invalid then m.download = r.data.download : showTitleDownloadActions() : return
        showDetails()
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
        if r.data <> invalid and r.data.imagem <> invalid then m.poster.uri = r.data.imagem else m.poster.uri = ""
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
        if rows.count() = 0 and m.favoritosAtivo then m.message.text = "Nenhum favorito. Adicione títulos pelo site no PC ou telefone."
    else if kind = "continueList"
        for each v in d
            x = {nome:v.titulo,pagina:v.pagina,fonte:v.fonte,imagem:v.imagem}
            rows.push({label:v.titulo + " | " + v.episodio,data:x})
        end for
        if rows.count() = 0 then rows.push({label:"Nenhum título em andamento"})
        m.mode = "continueList" : showList("CONTINUAR ASSISTINDO", rows)
    else if kind = "genres"
        rows = [{label:"Todos os gêneros",action:""}]
        for each g in d
            rows.push({label:g.nome,action:g.id})
        end for
        m.mode = "genres" : showList("FILTRAR POR GÊNERO", rows)
    else if kind = "ficha" or kind = "fichaRefresh"
        if kind = "fichaRefresh" and m.mode <> "details" then return
        m.ficha = d : m.metadata = d.metadata
        showDetails()
    else if kind = "tempStarted"
        m.tempSession = d.sessao : m.currentVideo = invalid : m.mode = "tempPreparing"
        showList("PREPARANDO PARA ASSISTIR",[{label:"Cancelar",action:"cancel"}])
        m.message.text = "Baixando temporariamente; a reprodução começa após 100%."
        m.tempTimer.control = "start" : pollTemp()
    else if kind = "titleAdded" or kind = "titleControlled"
        request("/api/roku/ficha?url=" + m.item.pagina, "", "ficha")
    else if kind = "details" or kind = "detailsRefresh"
        if kind = "detailsRefresh" and m.mode <> "details" then return
        m.metadata = d
        showDetails()
    else if kind = "versions"
        if d.count() = 1 then request("/api/baixar", FormatJson({id:d[0].id}), "added") : return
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
                    m.list.content.getChild(j).title = rows[j].label
                end for
                m.rows = rows
            else
                oldFocus = m.list.itemFocused
                m.mode = "downloads" : showList("DOWNLOADS", rows)
                if oldFocus >= 0 and oldFocus < rows.count() then m.list.jumpToItem = oldFocus
            end if
        else
            m.mode = "downloads" : showList("DOWNLOADS", rows)
        end if
    else if kind = "library"
        for each x in d
            label = x.titulo + "  |  " + x.episodio + "  " + x.arquivo
            if x.historico <> invalid and x.historico.posicao > 0 then label = "▶ " + label
            rows.push({label:label, data:x})
        end for
        m.mode = "library" : showList("ASSISTIR  |  ▶ = já assistido", rows)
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
    oldFocus = 0
    if m.mode = "details" then oldFocus = m.list.itemFocused
    m.mode = "details" : m.recentVideo = invalid
    if m.ficha.videos <> invalid
        for each v in m.ficha.videos
            if m.recentVideo = invalid then m.recentVideo = v
            if v.historico <> invalid
                if m.recentVideo.historico = invalid or v.historico.atualizado > m.recentVideo.historico.atualizado then m.recentVideo = v
            end if
        end for
    end if
    rows = []
    if m.recentVideo <> invalid
        if m.recentVideo.historico <> invalid and m.recentVideo.historico.posicao > 3
            rows.push({label:"▶ Continuar: " + m.recentVideo.episodio + " " + m.recentVideo.arquivo,action:"resume"})
        end if
        rows.push({label:"Começar do zero",action:"restart"})
        rows.push({label:"Vídeos e episódios baixados",action:"videos"})
    end if
    rows.push({label:"Downloads e outras fontes",action:"versions"})
    rows.push({label:"▶ Assistir (cache temporário)",action:"watchTemp"})
    rows.push({label:"Baixar legenda PT-BR",action:"subtitles"})
    rows.push({label:"Elenco",action:"cast"})
    if m.metadata <> invalid and m.metadata.tipo = "tv" then rows.push({label:"Episódios da temporada (TMDB)",action:"episodes"})
    rows.push({label:"Atualizar este título",action:"review"})
    if m.ficha.temporadas <> invalid
        for each season in m.ficha.temporadas
            rows.push({label:"Temporada " + season.toStr(),action:"seasonEntry",data:season})
        end for
    end if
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
    elenco = ""
    if m.metadata.elenco <> invalid
        for each person in m.metadata.elenco
            if Len(elenco) > 120 then exit for
            if elenco <> "" then elenco = elenco + ", "
            elenco = elenco + person.nome
        end for
    end if
    m.synopsis.text = status + Chr(10) + meta + Chr(10) + descricao + Chr(10) + "Elenco: " + elenco
end sub
sub showTempVersions()
    rows = []
    for each v in m.ficha.versoes
        label = v.fonte + " | " + v.episodio + " " + v.idioma + " " + v.qualidade
        if v.direto = true then label = label + " | Download direto"
        rows.push({label:label,data:v})
    end for
    if rows.count() = 0 then rows.push({label:"Nenhuma fonte disponível"})
    m.mode = "tempVersions" : showList("ASSISTIR | ESCOLHA A FONTE OU EPISÓDIO",rows)
    iniciarSeeds()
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
        msg = d.mensagem : stopTemp() : showDetails() : m.message.text = msg : return
    end if
    if d.estado = "pronto" and m.mode = "tempPreparing" and d.videos <> invalid and d.videos.count() > 0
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
sub showTitleVersions()
    rows = []
    for each v in m.ficha.versoes
        label = v.fonte + " | " + v.episodio + " " + v.idioma + " " + v.qualidade
        label = label + " " + v.tamanho
        if v.direto = true then label = label + " | Download direto"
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
    for each row in m.rows
        if row.data <> invalid and row.data.hash <> invalid and row.data.hash <> "" and row.data.direto <> true
            temTorrent = true
        end if
    end for
    if temTorrent then consultarSeeds() : m.seedsTimer.control = "start"
end sub
sub consultarSeeds()
    if m.mode <> "tempVersions" and m.mode <> "titleVersions" then m.seedsTimer.control = "stop" : return
    if m.seedsTask <> invalid then return
    if m.seedsAttempts >= 12 then m.seedsTimer.control = "stop" : return
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/seeds?url=" + m.item.pagina
    m.seedsTask = t : m.seedsTaskPage = m.item.pagina : m.seedsAttempts = m.seedsAttempts + 1
    t.observeField("result", "seedsDone") : t.control = "RUN"
end sub
sub seedsDone()
    raw = m.seedsTask.result : code = m.seedsTask.status : page = m.seedsTaskPage : m.seedsTask = invalid
    if (m.mode <> "tempVersions" and m.mode <> "titleVersions") or m.item.pagina <> page then return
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
            if data = invalid or data.estado = "indisponivel"
                label = label + " | Seeds: indisponível"
            else if data.estado = "consultando"
                label = label + " | Seeds: consultando" : pending = true
            else
                label = label + " | Seeds: ~" + data.seeds.toStr()
            end if
            row.label = label : m.list.content.getChild(i).title = label
        end if
    end for
    if not pending then m.seedsTimer.control = "stop"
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
sub showSeasonDetail()
    rows = [] : versions = []
    for each v in m.ficha.versoes
        if v.temporada = m.season then versions.push(v)
    end for
    if versions.count() > 0 then rows.push({label:"Fontes e downloads da temporada",action:"seasonVersions",data:versions})
    if m.ficha.episodios_ficha <> invalid
        for each ep in m.ficha.episodios_ficha
            if ep.temporada = m.season then rows.push({label:"EP " + ep.numero.toStr() + " · " + ep.nome,action:"episodeEntry",data:ep})
        end for
    end if
    if rows.count() = 0 then rows.push({label:"Nenhum episódio identificado"})
    m.mode = "seasonDetail" : showList("TEMPORADA " + m.season.toStr(),rows)
end sub
sub showSeasonVersions()
    rows = []
    for each v in m.seasonVersions
        label = v.fonte + " | " + v.episodio + " " + v.idioma + " " + v.qualidade
        if v.direto = true then label = label + " | Download direto"
        rows.push({label:label,data:v})
    end for
    m.mode = "seasonVersions" : showList("FONTES DA TEMPORADA",rows)
end sub
sub showSeasonVersionActions()
    rows = [{label:"Assistir (cache temporário)",action:"watch"}]
    if m.selectedVersion.download <> invalid
        rows.push({label:"Gerenciar download",action:"manage"})
    else
        rows.push({label:"Baixar no PC",action:"download"})
    end if
    m.mode = "seasonVersionActions" : showList("ESCOLHA UMA AÇÃO",rows)
end sub
sub showEpisodeDetail()
    if m.episode = invalid then return
    ep = m.episode : rows = [{label:"Baixar legenda PT-BR deste episódio",action:"epSubtitles"}]
    if ep.videos <> invalid
        for each v in ep.videos
            label = "▶ " + v.arquivo
            if v.historico <> invalid then label = "▶ Continuar | " + int(v.historico.posicao/60).toStr() + " min"
            rows.push({label:label,action:"epPlay",data:v})
        end for
    end if
    if ep.versoes <> invalid
        for each v in ep.versoes
            info = v.fonte + " " + v.idioma + " " + v.qualidade
            rows.push({label:"▶ Assistir | " + info,action:"epWatch",data:v})
            if v.download <> invalid
                rows.push({label:"Download: " + estadoDownload(v.download) + " " + int(v.download.progress*100).toStr() + "% | " + info,action:"epManage",data:v})
            else
                rows.push({label:"Baixar no PC | " + info,action:"epDownload",data:v})
            end if
        end for
    end if
    if rows.count() = 0 then rows.push({label:"Nenhuma fonte identificada para este episódio"})
    m.mode = "episodeDetail"
    showList("T" + ep.temporada.toStr() + " · EP " + ep.numero.toStr() + " | " + ep.nome,rows)
    m.list.numRows = 4 : m.poster.uri = ep.imagem
    m.synopsis.visible = true : m.synopsis.text = ep.sinopse
    if m.synopsis.text = "" then m.synopsis.text = "Sinopse indisponível."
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
    m.video.content = node : m.video.visible = true : m.video.setFocus(true) : m.video.control = "play"
    m.lastPosition = 0
end sub
sub videoPosition()
    if m.video.position > 0 and abs(m.video.position - m.lastPosition) >= 15
        m.lastPosition = m.video.position
        saveProgress()
    end if
end sub
sub saveProgress()
    if m.currentVideo = invalid or m.video.duration <= 0 then return
    t = CreateObject("roSGNode", "RequestTask")
    t.base = m.base : t.token = m.token : t.path = "/api/progresso"
    t.payload = FormatJson({id:m.currentVideo.id, posicao:m.video.position, duracao:m.video.duration})
    m.currentVideo.historico = {posicao:m.video.position, duracao:m.video.duration}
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
        wasTemp = m.tempSession <> invalid
        stopTemp() : m.video.visible = false : m.list.setFocus(true)
        if wasTemp then showDetails()
        m.message.text = "Não foi possível reproduzir este formato no Roku. Confira o arquivo ou converta pelo catálogo."
    else if m.video.state = "finished"
        wasTemp = m.tempSession <> invalid
        saveProgress() : stopTemp() : m.video.visible = false : m.list.setFocus(true)
        if wasTemp then showDetails()
    end if
end sub
function onKeyEvent(key as string, press as boolean) as boolean
    if not press then return false
    if key = "options" and m.mode = "catalog" and m.grid.visible
        showMenu()
        return true
    end if
    if key = "back"
        if m.video.visible
            wasTemp = m.tempSession <> invalid
            saveProgress() : stopTemp() : m.video.control = "stop" : m.video.visible = false : m.list.setFocus(true)
            if wasTemp then showDetails()
        else if m.mode = "tempPreparing" or m.mode = "tempVideos" or m.mode = "tempVideoActions"
            stopTemp() : showDetails()
        else if m.mode = "subtitleResults"
            if m.subtitleContext.episodio > 0 then showEpisodeDetail() else showDetails()
        else if m.mode = "tempVersions"
            showDetails()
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
            showSeasonDetail()
        else if m.mode = "seasonDetail"
            showDetails()
        else if m.mode = "episodeDetail"
            if m.season <> invalid then showSeasonDetail() else showDetails()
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
