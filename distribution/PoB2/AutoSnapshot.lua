-- Optional local feature of the PoB2 character importer. No login data leaves PoB2.
local state = { due = os.time() + 6, status = "waiting", failures = 0, check = 0 }
local fileName, request = "AutoSnapshot.txt", "WaystoneLink.txt"
local function valid(name)
    return type(name) == "string" and #name > 0 and #name <= 256 and not name:find("[^%w_\128-\255]")
end
local f = io.open(fileName, "r")
if f then
    state.active = f:read("*l") == "on"
    state.hero = f:read("*l")
    f:close()
    if not valid(state.hero) then state.active, state.hero = false, nil end
end

local function save(hero, active)
    if not valid(hero) then return false end
    local output = io.open(fileName, "w")
    if not output then state.status = "cannot save setting" return false end
    local ok = output:write(active and "on\n" or "off\n", hero, "\n")
    output:close()
    if not ok then return false end
    state.hero, state.active, state.pending = hero, active, false
    state.status = "waiting"
    return true
end

local function choose(hero)
    if save(hero, true) then
        os.remove(request)
        state.due = os.time()
    end
end

local function button(tab)
    local control = new("ButtonControl"):ButtonControl(
        { "TOPLEFT", tab.controls.sectionCharImport, "TOPLEFT" }, { 6, 175, 620, 20 }, "",
        function()
            if state.pending then
                local list = tab.controls.charSelect
                local entry = list.list[list.selIndex]
                if entry and entry.char then choose(entry.char.name) end
            else
                save(state.hero, not state.active)
            end
        end)
    control.label = function()
        if state.pending then return "Waystone   /   Use selected character" end
        return "Auto snapshot   /   "..(state.hero or "").."   /   "..
            (state.active and ("every 2 min   /   "..state.status.."   /   Pause") or "paused   /   Resume")
    end
    control.shown = function()
        if state.pending then return tab.charImportMode == "SELECTCHAR" end
        return state.hero ~= nil and tab.charImportMode ~= "AUTHENTICATION"
    end
    tab.controls.autoCharacterSnapshot = control
end

local function finish(body, err)
    state.busy = false
    local now = os.time()
    if err or type(body) ~= "string" then
        state.failures = math.min(state.failures + 1, 5)
        state.due = math.max(now + 120 * 2 ^ state.failures, tonumber(body) or 0)
        state.status = "retry "..os.date("%H:%M",state.due)
        return
    end
    state.failures, state.due = 0, now + 120
    state.status = "last "..os.date("%H:%M:%S", now)
end

-- A fresh request comes only from the user's Connect button. Resolve a log
-- hint against the authenticated account's list, never request an arbitrary name.
local function readRequest(app)
    local r = io.open(request, "r")
    if not r then return end
    local action, wanted = r:read("*l"), r:read("*l") or ""
    r:close()
    if action == "off" then
        state.pending, state.active = false, false
        if state.hero then save(state.hero, false) end
        os.remove(request)
    elseif action == "connect" and (not state.pending or wanted ~= state.wanted) then
        state.pending, state.wanted, state.active, state.lookup = true, wanted, false, 0
        if app.mode == "LIST" then app:SetMode("BUILD", false, "Unnamed build") end
        state.showImport = true
    end
end

local function connect(tab)
    if tab.charImportMode == "GETACCOUNTNAME" and os.time() >= state.lookup then
        state.lookup = os.time() + 120
        tab:DownloadCharacterList()
    elseif tab.charImportMode == "SELECTCHAR" and tab.lastCharList then
        local match
        for _,char in ipairs(tab.lastCharList) do
            if not char.deleted and valid(char.name) and
            (state.wanted == "" or char.name:lower() == state.wanted:lower()) then
                if match then return end
                match = char.name
            end
        end
        if match then choose(match) end
    end
end

local function tick(app)
    if os.time() >= state.check then
        state.check = os.time()+2
        readRequest(app)
    end
    if (state.active or state.pending) and not state.timer and not state.noTimer and LaunchSubScript then
        state.timer = LaunchSubScript([[
            local clock = require("socket")
            clock.sleep(10)
            return true
        ]], "", "")
        if not state.timer then
            state.noTimer = true
        else
            launch:RegisterSubScript(state.timer, function(ok)
                state.timer = nil
                if ok then tick(app) else state.noTimer = true end
            end)
        end
    end
    local tab = app.mode == "BUILD" and app.modes.BUILD.importTab
    if not tab or not app.api or app.popups[1] then return end
    if state.showImport then app.modes.BUILD.viewMode, state.showImport = "IMPORT", false end
    if not tab.controls.autoCharacterSnapshot then button(tab) end
    if state.pending then connect(tab) end
    if not state.active or not state.hero or state.busy or os.time() < state.due then return end
    if tab.charImportMode ~= "GETACCOUNTNAME" and tab.charImportMode ~= "SELECTCHAR" then return end
    state.due, state.busy, state.status = os.time()+120, true, "updating"
    app.api:DownloadCharacter("poe2",state.hero,finish)
end
return { tick = tick }
