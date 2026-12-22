local make = assert(loadfile("app/src/main/assets/retro/picochessbridge/artwork_board.lua"))()
local full = {}
for r = 1, 8 do
    for f in ("abcdefgh"):gmatch(".") do
        full["autozug_keypad_" .. f .. r] = {set_state=function() end}
    end
end
local empty_board = {}
for r = 1, 8 do empty_board[r] = {0,0,0,0,0,0,0,0} end
local function run(names, items, selected, opted, expect)
    local target = {view_names=names, view_index=selected}
    setmetatable(target,{__index=function(t,k)
        if k == "current_view" then return {items=items[t.view_index] or {}} end
    end})
    local machine = {time={as_double=function() return 1 end},render={ui_target=target}}
    local update = make(opted)
    update(machine, empty_board)
    assert(target.view_index == expect, string.format("wanted %d got %d",expect,target.view_index))
end
local views={"Vertical - Contrast - Classic","Vertical - Realistic - Classic","Vertical - Realistic - Green"}
run(views,{[3]=full},1,true,3)
run(views,{},1,true,2)
run(views,{[3]=full},1,false,1)
run({"Screen 0 Standard (4:3)","2D Artwork by Luis (SBI)","Artwork by Luis","3D Artwork by Luis"},{},1,true,1)
run({"Screen 0 Standard (4:3)","Screen 0 Pixel Aspect (4:3)"},{},1,true,1)
-- Production merged archive puts the verified photo *after* generic realistic.
local actual={"Vertical - Contrast - Classic","Vertical - Contrast - Green",
    "Vertical - Realistic - Classic","Vertical - Realistic - Green",
    "Horizontal - Contrast - Classic","Horizontal - Contrast - Green",
    "Horizontal - Realistic - Classic","Horizontal - Realistic - Green",
    "Realistic - Artwork by Luis"}
run(actual,{},3,true,9)
run(actual,{},3,false,3)
run(actual,{[4]=full},3,true,4)
run({"Vertical - Realistic - Classic","Realistic 3D Artwork by Luis"},{},1,true,1)
print("PASS Retro artwork policy: Autozug Green, no global green, native default unchanged, explicit config, no-layout fallback")
