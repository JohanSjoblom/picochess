interface = load_interface("ccmk5")

function interface.get_module()
	return "SciSys Chess Champion Mark VI"
end

function interface.get_author()
	return "David Broughton & Mark Taylor"
end

function interface.setup_machine()
	local throttled_state = machine.video.throttled
	machine.video.throttled = false
	emu.wait(5)
	if ioport.ports[":IN.6"]:read() & 0x20 ~= 0 then
		ioport.ports[":IN.6"]:field(0x20):set_value(1)
		machine:soft_reset()
	end
	sb_reset_board(":board")
	interface.turn = true
	interface.color = "B"
	emu.wait(2)
	send_input(":IN.0", 0x02, 0.5) -- New Game
	emu.wait(0.5)
	send_input(":IN.3", 0x08, 0.5) -- Yes
	emu.wait(0.5)
	machine.video.throttled = throttled_state
	interface.cur_level = ""
	interface.setlevel()
end

-- The moves go in through the keypad with the board sensors off (setup_machine),
-- the board only shows them.
local keypad_set_pos = interface.set_pos
local keypad_select_piece = interface.select_piece
local keypad_promote = interface.promote

function interface.set_pos(mode)
	local tag = keypad_set_pos(mode)
	return mode == 0 and ":board" or tag
end

function interface.select_piece(x, y, event)
	keypad_select_piece(x, y, event)
	if (event == "en_passant") then
		sb_remove_piece(":board", x, y)
	elseif (event ~= "capture") then
		sb_move_piece(":board", x, y)
	end
end

function interface.promote(x, y, piece)
	keypad_promote(x, y, piece)
	sb_promote(":board", x, y, piece)
end

return interface
