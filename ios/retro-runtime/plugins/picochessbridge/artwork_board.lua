-- Read-only view of the UCI board for user-supplied Autozug artwork.
-- Never attach pointer callbacks, send input, or alter the emulated machine.
local prefixes = {"autozug_boris_", "autozug_keypad_"}
local files = "abcdefgh"
local controls = {"edit","turn","remove","clear","initial","apply","undo","redo",
    "promote_queen","promote_rook","promote_bishop","promote_knight"}

local function autozug(items)
    for _, prefix in ipairs(prefixes) do
        local count = 0
        for y = 1, 8 do
            for x = 1, 8 do
                if items[prefix .. files:sub(x,x) .. y] then count = count + 1 end
            end
        end
        if count == 64 then return true end
    end
    return false
end

local function preference(label, custom_green)
    local name = label:lower()
    if name:match("^screen %d") or name:find("internal layout",1,true) or
        name:find("contrast",1,true) or name:find("wireframe",1,true) or
        name:match("^display") then return 0 end
    if name:match("^realistic native %- ") then return 98 end
    local green = name:match("%f[%a]green%f[%A]")
    if green then
        if custom_green and name:find("realistic",1,true) then return 100 end
        return 0
    end
    -- Exact label promised by our audited merger; don't elevate every artwork credit.
    if name == "realistic - artwork by luis" then return 95 end
    if name:find("realistic",1,true) then return 90 end
    return 0
end

local function choose(target, wanted)
    local initial, selected = target.view_index, target.view_index
    local ok, err = pcall(function()
        local names = target.view_names
        if wanted and wanted ~= "1" then for i=1,#names do if names[i]==wanted then selected=i;return end end end
        local score = preference(names[initial] or "", false)
        for i = 1, #names do
            local name, custom_green = names[i], false
            if name:lower():find("realistic",1,true) and name:lower():match("%f[%a]green%f[%A]") then
                target.view_index = i
                local view = target.current_view
                custom_green = view ~= nil and autozug(view.items)
            end
            local rank = preference(name, custom_green)
            if rank > score then selected, score = i, rank end
        end
    end)
    target.view_index = ok and selected or initial
    if not ok then error(err) end
end

local function bind(items)
    for _, prefix in ipairs(prefixes) do
        local squares = {}
        for y = 1, 8 do
            for x = 1, 8 do
                local item = items[prefix .. files:sub(x,x) .. y]
                if item then squares[#squares+1] = {x=x, y=y, item=item} end
            end
        end
        if #squares == 64 then
            -- These two widgets belong to standalone Autozug/Vision. State 0
            -- is a visible button state, so use MAME's per-item colour callback.
            -- Leave their artwork files, dimensions and unrelated items intact.
            for _, name in ipairs({"rotate", "controls"}) do
                local item = items[prefix .. name]
                if item and emu and emu.render_color and item.set_color_callback then
                    local transparent = emu.render_color(0, 0, 0, 0)
                    item:set_color_callback(function() return transparent end)
                end
            end
            local function hide(name)
                local item = items[prefix .. name]
                if item then item:set_state(0) end
            end
            for _, name in ipairs(controls) do hide(name) end
            for id = 1, 12 do
                hide("palette_" .. id)
                hide("palette_background_" .. id)
                hide("palette_" .. id .. "_selected")
            end
            return squares
        end
    end
    return false
end

return function(prefer_realistic, report_view, interactive)
    local state, next_update = {}, -1
    return function(machine, board)
        if not board then return end
        local now = machine.time:as_double()
        if now < next_update and now > next_update - 0.35 then return end
        next_update = now + 0.12
        local target = machine.render.ui_target
        if not target then return end
        local view = target.current_view
        if not view then return end
        if prefer_realistic then
            local wanted=prefer_realistic
            prefer_realistic = false
            choose(target, wanted)
            if report_view then report_view(target.view_names[target.view_index]) end
            view = target.current_view
            if not view then return end
        end
        if interactive then return end
        if state.index ~= target.view_index or state.target ~= target then
            state = {index=target.view_index, target=target, squares=bind(view.items)}
        end
        if not state.squares then return end
        for _, square in ipairs(state.squares) do
            local p = board[square.y][square.x]
            local id = p == 0 and 0 or 7 - math.abs(p) + (p < 0 and 6 or 0)
            if square.id ~= id then
                square.item:set_state(id)
                square.id = id
            end
        end
    end
end
