sub init()
    m.top.functionName = "runRequest"
end sub
sub runRequest()
    x = CreateObject("roUrlTransfer")
    p = CreateObject("roMessagePort")
    x.SetMessagePort(p)
    path = m.top.path
    marker = Instr(1, path, "&busca=")
    if marker > 0 then path = Left(path, marker + 6) + x.Escape(Mid(path, marker + 7))
    marker = Instr(1, path, "?url=")
    if marker > 0 then path = Left(path, marker + 4) + x.Escape(Mid(path, marker + 5))
    x.SetUrl(m.top.base + path)
    x.AddHeader("Cookie", "acesso=" + m.top.token)
    x.AddHeader("Origin", m.top.base)
    if m.top.payload <> ""
        x.AddHeader("Content-Type", "application/json")
        started = x.AsyncPostFromString(m.top.payload)
    else
        started = x.AsyncGetToString()
    end if
    if not started
        m.top.status = -1
        m.top.result = "Não foi possível iniciar a conexão"
        return
    end if
    msg = wait(m.top.timeoutMs, p)
    if type(msg) = "roUrlEvent"
        m.top.status = msg.GetResponseCode()
        m.top.result = msg.GetString()
    else
        x.AsyncCancel()
        m.top.status = -1
        m.top.result = "Tempo de conexão esgotado"
    end if
end sub
