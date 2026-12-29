-- license:BSD-3-Clause
-- copyright-holders:Carl
-- Layout scripts should return a table and a string.  The table can have two optional keys reset and frame
-- which have functions for values called on reset and frame draw respectively and the string is a unique name.
local exports = {
	name = "layout",
	version = "0.0.1",
	description = "Layout helper plugin",
	license = "BSD-3-Clause",
	author = { name = "Carl" } }

local layout = exports

local frame_subscription, stop_subscription

function layout.startplugin()
	local scripts = {}
	local counter, last_debug
	-- Original Randy robotadv read-only forearm cam helper. Never expose a writable item.
	local function novag_counter(machine)
		if machine.system.name ~= "robotadv" then return nil end
		if counter == nil then
			local items = machine.devices[":"].items
			local index = items and items["0/m_counter"]
			local item = index and emu.item and emu.item(index)
			counter = item and item.size == 4 and item.count == 4 and item or false
		end
		if counter then return counter:read(1) end
	end
	local function prepare_layout(file, script)
		local env = {
			machine = manager.machine,
			emu = {
				device_enumerator = emu.device_enumerator,
				palette_enumerator = emu.palette_enumerator,
				screen_enumerator = emu.screen_enumerator,
				cassette_enumerator = emu.cassette_enumerator,
				image_enumerator = emu.image_enumerator,
				slot_enumerator = emu.slot_enumerator,
				attotime = emu.attotime,
				render_bounds = emu.render_bounds,
				render_color = emu.render_color,
				bitmap_ind8 = emu.bitmap_ind8,
				bitmap_ind16 = emu.bitmap_ind16,
				bitmap_ind32 = emu.bitmap_ind32,
				bitmap_ind64 = emu.bitmap_ind64,
				bitmap_yuy16 = emu.bitmap_yuy16,
				bitmap_rgb32 = emu.bitmap_rgb32,
				bitmap_argb32 = emu.bitmap_argb32,
				print_verbose = emu.print_verbose,
				print_error = emu.print_error,
				print_warning = emu.print_warning,
				print_info = emu.print_info,
				print_debug = emu.print_debug },
			file = file,
			math = math,
			print = print,
			pairs = pairs,
			ipairs = ipairs,
			string = string,
			tonumber = tonumber,
			tostring = tostring,
			table = table }
		if env.machine.system.name == "robotadv" then
			env.emu.novag_forearm_counter=function() return novag_counter(env.machine) end
			-- The existing browser-converted layout reads a phase output, but the
			-- original layout reads the save-item helper. Adapt exactly that one
			-- expression at load, with no machine or artwork-archive mutation.
			env.emu.novag_forearm_phase=function(raw)
				local phase=type(raw)=="number" and raw%2000000+1 or 0
				if last_debug~=phase then
					last_debug=phase
					local f=io.open('/session/novag-geometry','wb')
					if f then f:write(tostring(raw or -1)..','..tostring(phase)..','..tostring(phase));f:close() end
				end
				return phase
			end
			local old='local lever=read_output("novag_lift_phase")'
			local first,last=script:find(old,1,true)
			if first and not script:find(old,last+1,true) then
				local replacement='local lever=emu.novag_forearm_phase(emu.novag_forearm_counter())'
				script=script:sub(1,first-1)..replacement..script:sub(last+1)
			end
		end
		local script, err = load(script, script, "t", env)
		if not script then
			emu.print_warning("error loading layout script " .. err)
			return
		end
		local hooks = script()
		if hooks ~= nil then
			table.insert(scripts, hooks)
		end
	end

	emu.register_callback(prepare_layout, "layout")
	frame_subscription = emu.add_machine_frame_notifier(function ()
		if manager.machine.paused then
			return
		end
		for num, scr in pairs(scripts) do
			if scr.frame then
				scr.frame()
			end
		end
	end)
	emu.register_prestart(function ()
		counter,last_debug=nil,nil
		for num, scr in pairs(scripts) do
			if scr.reset then
				scr.reset()
			end
		end
	end)
	stop_subscription = emu.add_machine_stop_notifier(function ()
		scripts = {}
		counter,last_debug=nil,nil
	end)
end

return exports
