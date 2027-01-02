-- Private browser adaptation of the original Randy Novag Robot event plugin.
-- Only append real output events; never change firmware, emulator speed, or artwork.
local plugin,subscriptions = {},{}
local views={['Artwork by Luis - 3D Arm']=true,['Artwork by Luis - 3D Arm - PicoChess UCI']=true,['Vertical - 3D Robot - Classic']=true,['Vertical - 3D Robot - Green']=true,['Horizontal - 3D Robot - Classic']=true,['Horizontal - 3D Robot - Green']=true}
function plugin.startplugin()
 local event_path='/session/novag-events'
 local enabled_path='/session/novag-visible'
 local last_x,last_y,last_open,last_motion,last_view,last_token
 local motor,lift,active=false,false,false
 local function output_value(machine,name)
  local driver=machine.devices[':']
  if driver and driver.output then return driver:output(name):get() end
  return machine.output:get_value(name)
 end
 local function send(event)
  local stream=io.open(event_path,'ab');if stream then stream:write(event,'\n');stream:close() end
 end
 local function set_motor(moving)
  if moving~=motor then motor=moving;send(moving and 'motor_on' or 'motor_off') end
 end
 local function silence()
  if active or motor or lift or last_x~=nil then send('silence') end
  motor,lift,active=false,false,false
  last_x,last_y,last_open,last_motion,last_view,last_token=nil,nil,nil,nil,nil
 end
 local function selected(machine)
  for _,target in pairs(machine.render.targets) do
   if not target.hidden then return target.view_names[target.view_index] end
  end
 end
 local function ready(machine)
  if not machine or machine.system.name~='robotadv' or machine.paused then return false end
  if not machine.video.throttled or math.abs((machine.video.throttle_rate or 1)-1)>0.001 then return false end
  local f=io.open(enabled_path,'rb');if not f then return false end;local token=f:read('*a');f:close()
  local view=selected(machine);if not views[view] then return false end
  return true,view,token
 end
 local function frame()
  local machine=manager.machine
  local ok,view,token=ready(machine)
  if not ok then silence();return end
  if active and (view~=last_view or token~=last_token) then silence() end
  if not active then active=true;last_view=view;last_token=token;send('view:'..view) end
  local position=output_value(machine,'pos_x');local x,y=position & 0x7ff,output_value(machine,'pos_y')
  if y==0 then return end
  local now=machine.time:as_double();local open=(position & 0x800)~=0
  local lifting=output_value(machine,'motor1')~=0
  if lifting~=lift then lift=lifting;send(lift and 'lift_on' or 'lift_off') end
  if last_x then
   if x~=last_x or y~=last_y then last_motion=now;set_motor(true)
   elseif last_motion and now-last_motion>=0.085 then set_motor(false) end
   if open~=last_open then send(open and 'release' or 'grip') end
  end
  last_x,last_y,last_open=x,y,open
 end
 subscriptions.frame=emu.add_machine_frame_notifier(function()
  local ok,err=pcall(frame);if not ok then silence();if not plugin.reported then plugin.reported=true;emu.print_error('[NOVAG SOUND] '..tostring(err)) end end
 end)
 subscriptions.pause=emu.add_machine_pause_notifier(silence)
 subscriptions.reset=emu.add_machine_reset_notifier(silence)
 subscriptions.stop=emu.add_machine_stop_notifier(silence)
 if emu.add_machine_post_load_notifier then subscriptions.load=emu.add_machine_post_load_notifier(silence) end
end
return plugin
