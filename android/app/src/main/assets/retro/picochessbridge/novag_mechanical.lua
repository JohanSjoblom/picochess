-- Original Novag position/motor/claw cues, with session + exact view gating.
return function(path)
    local self={}
    local epoch,view,last_x,last_y,last_open,last_motion,last_tick
    local motor,lift=false,false
    local function send(event)
        if not epoch then return end
        local f=io.open(path.."/novag-audio-events","ab")
        if f then f:write(epoch," ",event,"\n");f:close() end
    end
    local function clear()
        send("silence")
        epoch,view,last_x,last_y,last_open,last_motion,last_tick=nil,nil,nil,nil,nil,nil,nil
        motor,lift=false,false
    end
    local function token()
        local f=io.open(path.."/novag-audio-gate","rb")
        if not f then return nil end
        local value=f:read(33);f:close()
        if value and #value==32 and value:match("^[a-f0-9]+$") then return value end
    end
    local function active_view(machine)
        for _, target in pairs(machine.render.targets) do
            if not target.hidden then
                local n=target.view_names[target.view_index]
                if n=="Artwork by Luis - 3D Arm" or
                    n=="Artwork by Luis - 3D Arm - PicoChess UCI" or
                    n=="Vertical - 3D Robot - Classic" or n=="Vertical - 3D Robot - Green" or
                    n=="Horizontal - 3D Robot - Classic" or n=="Horizontal - 3D Robot - Green" then return n end
                return nil
            end
        end
        return false
    end
    local function output(machine,name)
        local ok,value=pcall(function() return machine.devices[":"]:output(name):get() end)
        if ok and type(value)=="number" then return value end
        return machine.output:get_value(name)
    end
    self.clear=clear
    self.frame=function(machine)
        local key=token()
        local selected=machine and active_view(machine)
        if not key or not machine or machine.system.name~="robotadv" or machine.paused or
            not machine.video.throttled or not selected then
            if epoch then clear() end
            return
        end
        if key~=epoch or selected~=view then clear();epoch=key;view=selected end
        local now=machine.time:as_double()
        if not last_tick or now-last_tick>=.10 or now<last_tick then
            send("tick");last_tick=now
        end
        local position=output(machine,"pos_x")
        local x,y=position & 0x7ff,output(machine,"pos_y")
        if y==0 then return end
        local opened=(position & 0x800)~=0
        local lifting=output(machine,"motor1")~=0
        if lifting~=lift then lift=lifting;send(lift and "lift_on" or "lift_off") end
        if last_x then
            local moving=motor
            if x~=last_x or y~=last_y then last_motion=now;moving=true
            elseif last_motion and now-last_motion>=.085 then moving=false end
            if moving~=motor then motor=moving;send(motor and "motor_on" or "motor_off") end
            if opened~=last_open then send(opened and "release" or "grip") end
        end
        last_x,last_y,last_open=x,y,opened
    end
    return self
end
