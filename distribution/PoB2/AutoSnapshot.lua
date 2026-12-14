-- Optional local feature of the PoB2 character importer. No changes to the open build.
local state = { due = os.time() + 6, status = "waiting", failures = 0 }
local fileName = "AutoSnapshot.txt"
local f = io.open(fileName, "r")
if f then
    state.active = f:read("*l") == "on"
    state.hero = f:read("*l")
    f:close()
end
local function button(tab)
    local control = new("ButtonControl"):ButtonControl(
        { "TOPLEFT", tab.controls.sectionCharImport, "TOPLEFT" }, { 6, 175, 620, 20 }, "",
        function()
            local output = io.open(fileName, "w")
            if not output then state.status = "cannot save setting" return end
            state.active = not state.active
            output:write(state.active and "on\n" or "off\n", state.hero, "\n")
            output:close()
            if state.active then state.status = "waiting" end
        end)
    control.label = function()
        return "Auto snapshot   /   "..state.hero.."   /   "..
            (state.active and ("every 2 min   /   "..state.status.."   /   Pause") or "paused   /   Resume")
    end
    control.shown = function() return tab.charImportMode ~= "AUTHENTICATION" end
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
local function tick(app)
    if state.active and not state.timer and not state.noTimer and LaunchSubScript then
        -- Some Windows drivers stop rendering a minimized window. Schedule the
        -- same check from the application's own task completion queue too.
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
    if not state.hero or not state.hero:match("^[a-zA-Z0-9_]+$") or #state.hero > 64 then return end
    local tab = app.mode == "BUILD" and app.modes.BUILD.importTab
    if not tab or not app.api then return end
    if not tab.controls.autoCharacterSnapshot then button(tab) end
    if not state.active or state.busy or os.time() < state.due or app.popups[1] then return end
    if tab.charImportMode ~= "GETACCOUNTNAME" and tab.charImportMode ~= "SELECTCHAR" then return end
    state.due, state.busy, state.status = os.time()+120, true, "updating"
    -- Stock PoB2 owns the login, refresh and rate limiter. It writes its normal local response file.
    app.api:DownloadCharacter("poe2",state.hero,finish)
end
return { tick = tick }
