local plugin = {}
local subscriptions = {}
local files = "abcdefgh"
local prefixes = {"autozug_keypad_", "autozug_boris_"}
local function valid_number(n) return n and n>=1 and n<=12 end
function plugin.startplugin()
    local dir="/session/pico-boardbridge"
    if not dir or dir=="" then return end
    local board,legal,enabled,revision,fen,setup={},{},false,"locked","",false
    local view,prefix,squares
    local selected,drag,promote=nil,nil,nil
    local flipped=false
    local controls,editing,confirm,editpiece,editside=false,false,false,1,"w"
    local draft,undo,redo={}, {}, {}
    local next_poll=0
    local function copy(t) local r={} for k,v in pairs(t) do r[k]=v end return r end
    local function set(name,v)
        local item=view and view.items[prefix..name]
        if item then item:set_state(v) end
    end
    local function orient(square)
        if not flipped then return square end
        local f=files:find(square:sub(1,1),1,true); local rank=tonumber(square:sub(2))
        return files:sub(9-f,9-f)..(9-rank)
    end
    local function draw()
        if not view then return end
        if not setup then controls,editing,confirm=false,false,false end
        local pieces=editing and draft or board
        for square,_ in pairs(squares) do
            local real=orient(square)
            set(square,pieces[real] or 0)
            set(square.."_selected",selected==real and 1 or 0)
        end
        for c in ("abcdefgh12345678"):gmatch(".") do set("coord_"..c,flipped and 1 or 0) end
        set("rotate",flipped and 1 or 0)
        set("controls",controls and 1 or 0)
        set("edit",controls and (editing and 2 or 1) or 0)
        set("turn",controls and (editside=="w" and 1 or 2) or 0)
        for _,n in ipairs({"remove","clear","initial","apply","undo","redo"}) do set(n,controls and 1 or 0) end
        for i=1,12 do
            set("palette_"..i,controls and 1 or 0)
            set("palette_background_"..i,controls and 1 or 0)
            set("palette_"..i.."_selected",controls and editing and editpiece==i and 1 or 0)
        end
        for _,p in ipairs({"q","r","b","n"}) do
            local item=view.items[prefix.."promote_"..p] or view.items[prefix.."promote_"..({q="queen",r="rook",b="bishop",n="knight"})[p]]
            if item then item:set_state(promote and legal[promote..p] and 1 or 0) end
        end
    end
    local function submit(kind,payload)
        if revision=="locked" or (kind=="move" and not enabled) or (kind=="setup" and not setup) then return end
        local f=io.open(dir.."/request.tmp","w")
        if not f then return end
        f:write(revision.."|"..kind.."|"..payload.."\n");f:close()
        os.rename(dir.."/request.tmp",dir.."/request")
        enabled,setup=false,false;selected,drag,promote=nil,nil,nil
        emu.print_info("PicoChess artwork intent "..kind.." "..payload)
    end
    local function edited_fen()
        local symbols="PNBRQKpnbrqk";local ranks={}
        for rank=8,1,-1 do
            local row,n="",0
            for i=1,8 do
                local v=draft[files:sub(i,i)..rank] or 0
                if v==0 then n=n+1 else
                    if n>0 then row=row..n;n=0 end
                    row=row..symbols:sub(v,v)
                end
            end
            if n>0 then row=row..n end
            ranks[#ranks+1]=row
        end
        -- Explicit setup defaults conservatively to no castling/en-passant. Use main UI for full rights.
        return table.concat(ranks,"/").." "..editside.." - - 0 1"
    end
    local function hit(item,x,y)
        local b=item and item.bounds
        return b and x>=b.x0 and x<=b.x1 and y>=b.y0 and y<=b.y1
    end
    local function at(x,y)
        for sq,item in pairs(squares) do if hit(item,x,y) then return orient(sq) end end
    end
    local function named(name,x,y) return hit(view.items[prefix..name],x,y) end
    local function record()
        undo[#undo+1]=copy(draft);redo={};confirm=false
    end
    local function initial()
        local result={}
        local rank={4,2,3,5,6,3,2,4}
        for i=1,8 do local f=files:sub(i,i);result[f.."1"]=rank[i];result[f.."2"]=1;result[f.."7"]=7;result[f.."8"]=rank[i]+6 end
        return result
    end
    local function move(from,to)
        if not from or not to or from==to then return false end
        local m=from..to
        if legal[m] then submit("move",m);return true end
        for _,p in ipairs({"q","r","b","n"}) do if legal[m..p] then promote=m;return true end end
        return false
    end
    local function on_pointer(_,id,_,x,y,_,pressed,released)
        if not view or ((pressed | released)&1)==0 then return end
        if (pressed&1)~=0 and named("rotate",x,y) then flipped=not flipped;selected,drag=nil,nil;draw();return end
        if not (enabled or setup) then return end
        if (pressed&1)~=0 then
            if named("controls",x,y) and setup then controls=not controls;selected,drag,promote=nil,nil,nil;if not controls then editing,confirm=false,false end;draw();return end
            if controls and setup and named("edit",x,y) then editing=not editing;draft=copy(board);undo={};redo={};confirm=false;editside=fen:match(" ([wb]) ") or "w";draw();return end
            if editing then
                if named("apply",x,y) then
                    if confirm then submit("setup",edited_fen());editing,confirm=false,false else confirm=true;manager.machine:popmessage("Confirm setup: press Send position again. Castling/en-passant off; use PicoChess setup for rights.") end
                elseif named("turn",x,y) then editside=editside=="w" and "b" or "w";confirm=false
                elseif named("clear",x,y) then record();draft={}
                elseif named("initial",x,y) then record();draft=initial()
                elseif named("remove",x,y) then editpiece=0
                elseif named("undo",x,y) and #undo>0 then redo[#redo+1]=copy(draft);draft=table.remove(undo);confirm=false
                elseif named("redo",x,y) and #redo>0 then undo[#undo+1]=copy(draft);draft=table.remove(redo);confirm=false
                else
                    local handled=false
                    for i=1,12 do if named("palette_"..i,x,y) then editpiece=i;handled=true;break end end
                    if not handled then local sq=at(x,y);if sq then record();draft[sq]=editpiece end end
                end
                draw();return
            end
            if promote then
                for _,p in ipairs({"q","r","b","n"}) do
                    local long=({q="queen",r="rook",b="bishop",n="knight"})[p]
                    if (named("promote_"..p,x,y) or named("promote_"..long,x,y)) and legal[promote..p] then submit("move",promote..p);draw();return end
                end
                return
            end
            if not enabled then return end
            local sq=at(x,y)
            if sq then
                if selected and move(selected,sq) then draw();return end
                selected=nil
                for m,_ in pairs(legal) do if m:sub(1,2)==sq then selected=sq;drag=sq;break end end
            end
        elseif (released&1)~=0 and drag then
            local sq=at(x,y);if sq and sq~=drag then move(drag,sq) end;drag=nil
        end
        draw()
    end
    -- Approved supplemental-board centering: use runtime bounds, no view switch.
    -- Only named supplemental background and square IDs; real machine inputs untouched.
    local centered_items={}
    local function detach_centered()
        for _,item in ipairs(centered_items) do item:set_bounds_callback(nil) end
        centered_items={}
    end
    local function center_supplemental(v,pre)
        local bg=v.items["pico_supplemental_board_background"]
        if not bg then return end
        local b=bg.bounds
        local dx
        if v.name:match("^Vertical") then
            dx=.5-(b.x0+b.x1)*.5
        elseif v.name:match("^Horizontal") then
            -- All 240 validated horizontal views reserve x=-12..102.016 for the board;
            -- native board area x=8..96 (width 88). Center x=45.008, shift -6.992.
            dx=-(6.992/88)*(b.x1-b.x0)
        else return end
        if math.abs(dx)>.15 then return end
        local function attach(item)
            if not item then return end
            local r=item.bounds
            local x0,y0,x1,y1=r.x0,r.y0,r.x1,r.y1
            centered_items[#centered_items+1]=item
            item:set_bounds_callback(function()
                local delta=controls and 0 or dx
                return emu.render_bounds(x0+delta,y0,x1+delta,y1)
            end)
        end
        attach(bg)
        for i=1,8 do for r=1,8 do
            local sq=files:sub(i,i)..r
            attach(v.items[pre..sq]);attach(v.items[pre..sq.."_selected"])
        end end
        for c in ("abcdefgh12345678"):gmatch(".") do attach(v.items[pre.."coord_"..c]) end
        for _,n in ipairs({"rotate","controls","promote_q","promote_r","promote_b","promote_n"}) do attach(v.items[pre..n]) end
    end
    local function bind(v)
        detach_centered()
        if view then view:set_pointer_updated_callback(nil) end
        view,prefix,squares=nil,nil,nil; selected,drag,promote=nil,nil,nil;editing,confirm=false,false
        for _,pre in ipairs(prefixes) do
            local sqs={};local count=0
            for rank=1,8 do for i=1,8 do local s=files:sub(i,i)..rank;local item=v.items[pre..s];if item then sqs[s]=item;count=count+1 end end end
            if count==64 then view,prefix,squares=v,pre,sqs;center_supplemental(v,pre);view:set_pointer_updated_callback(on_pointer);draw();return end
        end
    end
    subscriptions.frame=emu.add_machine_frame_notifier(function()
        local target=manager.machine.render.ui_target
        if not target or not target.current_view then return end
        if view~=target.current_view then bind(target.current_view) end
        if not view then return end
        local now=manager.machine.time:as_double()
        if now<next_poll and now>next_poll-1 then return end;next_poll=now+.10
        local f=io.open(dir.."/state","r");if not f then enabled,setup=false,false;return end
        local r,allow,ls,newfen,newsetup=f:read("*l","*l","*l","*l","*l")
        local p={};for line in f:lines() do local sq,id=line:match("^([a-h][1-8]) (%d+)$");if sq and valid_number(tonumber(id)) then p[sq]=tonumber(id) end end;f:close()
        if r~=revision then selected,drag,promote=nil,nil,nil;editing,confirm=false,false;revision=r or "locked" end
        board=p;fen=newfen or "";enabled=allow=="1";setup=newsetup=="1"
        legal={};for m in (ls or ""):gmatch("%S+") do legal[m]=true end
        if not setup then editing,confirm=false,false;controls=false end
        draw()
    end)
end
return plugin
