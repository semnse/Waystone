"""The bridge runs with PoB2's own pinned LuaJIT in the isolated calculator.

See src/HeadlessWrapper.lua and src/Modules/Calcs.lua at pob_runtime.REVISION.
User input crosses the boundary as JSON data, never as executable Lua.
"""

SCRIPT = r"""
arg = {}
package.path = "./?.lua;./?/init.lua;../runtime/lua/?.lua;../runtime/lua/?/init.lua"
package.cpath = ""
package.loadlib = nil
package.preload["lua-utf8"] = open_utf8
open_utf8 = nil
require("lua-utf8")
print = function() end
io.read = function() error("initialisation") end
io.popen,os.execute,os.remove,os.rename,os.exit = nil,nil,nil,nil,nil
os.getenv = function() return nil end
local readfile = io.open
io.open = function(path, mode)
    if path:find(":",1,true) or path:find("..",1,true) or path:match("^[/\\]") or
       (mode and mode:match("[wa+]")) then return nil end
    return readfile(path,mode)
end
dofile("HeadlessWrapper.lua")
assert(build and not __mainObject__.promptMsg)
local json = require("dkjson")
local keys = {"CombinedDPS","AverageDamage","Life","EnergyShield","Armour","Evasion","HitChance",
  "TotalEHP","PhysicalMaximumHitTaken","FireMaximumHitTaken","ColdMaximumHitTaken",
  "LightningMaximumHitTaken","ChaosMaximumHitTaken","MovementSpeedMod","SpiritUnreserved",
  "ManaPerSecondCost","ManaRegenRecovery","ManaLeechRateTotal","ManaUnreserved",
  "FireResist","ColdResist","LightningResist","ChaosResist","Str","Dex","Int","ReqStr","ReqDex","ReqInt"}
local function snapshot(o)
    local result = {}
    for _, k in ipairs(keys) do
        local v = o[k]
        if type(v)=="number" and math.abs(v)<1e15 then result[k]=v end
    end
    return result
end

local function complete(item)
    if not item or not item.base then return false end
    for _,key in ipairs({"explicitModLines","implicitModLines","enchantModLines","runeModLines"}) do
        for _,m in ipairs(item[key] or {}) do
            if m.extra or not m.modList then return false end
        end
    end
    return true
end

local function agrees(item,stats)
    local w=item.weaponData and item.weaponData[1] or {}
    local a=item.armourData or {}
    local fields={aps=w.AttackRate,pdps=w.PhysicalDPS,dps=w.TotalDPS,
        armour=a.Armour,es=a.EnergyShield,evasion=a.Evasion}
    for _,k in ipairs({"aps","pdps","dps","armour","es","evasion"}) do
        if stats[k] and math.abs((fields[k] or 0)-stats[k])>0.05 then return false end
    end
    return true
end

local calculator,baseline,skill,average,active
local function load(q)
    calculator=nil
    loadBuildFromXML(q.xml,"Waystone")
    assert(not __mainObject__.promptMsg)
    local group=build.skillsTab.socketGroupList[q.group]
    if not group or not group.enabled or build.characterLevel~=q.level then return {error="build"} end
    build.mainSocketGroup=q.group
    for slotName,change in pairs(q.changes) do
        local slot=build.itemsTab.slots[slotName]
        local item=new("Item"):Item(change.card)
        if not slot or not item.base or not build.itemsTab:IsItemValidForSlot(item,slotName) then return {error="build"} end
        build.itemsTab:AddItem(item,true)
        if not complete(item) or not agrees(item,change.stats) then return {error="item"} end
        slot:SetSelItemId(item.id)
    end
    build.itemsTab:PopulateSlots()
    build.buildFlag=true
    runCallback("OnFrame")
    local main=build.calcsTab.mainEnv.player.mainSkill
    skill=main.activeEffect.grantedEffect.name
    average=not not main.skillData.showAverage
    active=build.itemsTab.activeItemSet.weaponSet or 1
    if skill~=q.skill or active~=q.set then return {error="skill"} end
    for _,gem in ipairs(group.gemList) do
        if gem.enabled and not gem.gemData then return {error="skill"} end
    end
    local calc,output=build.calcsTab:GetMiscCalculator()
    baseline=snapshot(output)
    local metric=average and "AverageDamage" or "CombinedDPS"
    if not baseline[metric] or baseline[metric]<=0 then return {error="skill"} end
    calculator=calc
    return {loaded=true,skill=skill,average=average,base=baseline}
end
local function compare(q)
    if not calculator then return {error="build"} end
    local item=new("Item"):Item(q.card)
    if not item.base then return {error="item"} end
    item:BuildModList()
    if not complete(item) or not agrees(item,q.stats) then return {error="item"} end
    local results={}
    for k,slotName in pairs(q.slots) do
        local slot=build.itemsTab.slots[slotName]
        local old=slot and build.itemsTab.items[slot.selItemId]
        if old and (not slot.weaponSet or slot.weaponSet==active)
            and build.itemsTab:IsItemValidForSlot(item,slotName) then
            local after=snapshot(calculator({repSlotName=slotName,repItem=item}))
            local without={}
            if next(q.needs) then
                local stripped=calculator({repSlotName=slotName})
                for _,a in ipairs({"Str","Dex","Int"}) do without[a]=stripped[a] end
            end
            results[k]={after=after,without=without,partial=not complete(old)}
        end
    end
    return {skill=skill,average=average,base=baseline,slots=results}
end

-- Import into a disposable copy. The parent only receives a calculated build.
local function refresh(q)
    calculator=nil
    if q.first then newBuild() else loadBuildFromXML(q.template,"Waystone") end
    assert(not __mainObject__.promptMsg)
    local tab=build.importTab
    local cfg=build.configTab
    local previousPenalty=cfg.input.resistancePenalty
    tab.controls.charImportTreeClearJewels.state=true
    tab.controls.charImportItemsClearItems.state=true
    tab.controls.charImportItemsClearSkills.state=true
    tab:ImportPassiveTreeAndJewels(q.hero)
    local ids,allocated={},{}
    for id,node in pairs(build.spec.tree.nodes) do
        if node.stringId then ids[node.stringId]=id end
    end
    for _,id in ipairs(q.hero.passives.hashes) do allocated[id]=true end
    for _,list in pairs(q.hero.passives.specialisations) do
        for _,id in ipairs(list) do allocated[id]=true end
    end
    for _,key in ipairs(q.added or {}) do
        if not allocated[ids[key]] then return {error="tree"} end
    end
    for _,key in ipairs(q.removed or {}) do
        if not ids[key] or allocated[ids[key]] then return {error="tree"} end
    end
    tab:ImportItemsAndSkills(q.hero)
    build.itemsTab.activeItemSet.weaponSet=q.set
    local mainIndex,choices=nil,{}
    for i,group in ipairs(build.skillsTab.socketGroupList) do
        local gem=group.gemList[1]
        local name=gem and gem.gemData and gem.gemData.name
        if name==q.skill and group.enabled then
            if not mainIndex or i==q.group then mainIndex=i end
        end
        if q.first and group.enabled and name then
            table.insert(choices,{index=i,name=name,supports=#group.gemList})
        end
        if q.reserveFloor and (name=="Herald of Blood" or name=="Herald of Ash" or name=="Attrition") then
            group.enabled,group.set1,group.set2,group.set3=true,true,true,true
        end
    end
    if q.first then
        -- Keep the guide preference when it works. Otherwise try supported skills first.
        table.sort(choices,function(a,b)
            if (a.index==mainIndex) ~= (b.index==mainIndex) then return a.index==mainIndex end
            if a.supports~=b.supports then return a.supports>b.supports end
            return a.index<b.index
        end)
        mainIndex=nil
        build.itemsTab:PopulateSlots()
        for _,choice in ipairs(choices) do
            build.mainSocketGroup=choice.index
            build.buildFlag=true
            runCallback("OnFrame")
            local main=build.calcsTab.mainEnv.player.mainSkill
            local metric=main.skillData.showAverage and "AverageDamage" or "CombinedDPS"
            if main.activeEffect.grantedEffect.name==choice.name and (build.calcsTab.mainOutput[metric] or 0)>0 then
                mainIndex=choice.index
                q.skill=choice.name
                break
            end
        end
    end
    if not mainIndex then return {error="skill"} end
    build.mainSocketGroup=mainIndex
    cfg.input.resistancePenalty=q.penalty or previousPenalty
    if q.reserveFloor then
        local blocks=cfg.configSets[cfg.activeConfigSetId].customModsList
        for _,block in ipairs(blocks) do
            if block.title=="Spirit floor for 3 active skills (estimate)" then
                block.enabled=not q.spiritReward
            end
        end
    end
    cfg:UpdateControls()
    cfg:BuildModList()
    build.itemsTab:PopulateSlots()
    build.buildFlag=true
    runCallback("OnFrame")
    local xml=build:SaveDB("code")
    local check=load({xml=xml,level=q.hero.level,skill=q.skill,group=mainIndex,set=q.set,changes={}})
    if not check.loaded then return check end
    return {xml=xml}
end

return function(request)
    local q=json.decode(request)
    if q.hero then return json.encode(refresh(q)) end
    if q.xml then return json.encode(load(q)) end
    return json.encode(compare(q))
end
"""
