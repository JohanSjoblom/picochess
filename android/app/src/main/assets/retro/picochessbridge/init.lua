local exports = {}
exports.name = "picochessbridge"
exports.version = "2026.09.01"
exports.description = "Chess UCI/XBoard Interface plugin"
exports.license = "The BSD 3-Clause License"
exports.author = { name = "Sandro Ronco, Franz Huber & Randy Reade" }

local frskip = 10
local ticker = 0

-- popup error message for unsupported underpromotions:
local prom_check = true

-- random start delay (0-1 sec) to avoid many duplicate games in engine matches:
local rand_delay = 1

-- max. random delay (sec) before sending a move to the engine:
local move_delay = 0

local wbgui = false
local module = ""
local editmode = 0
local setupmode = 0
local edit_num = 0
local loop_num = 0
local lastpos = "position startpos moves"

local plugin_path = ""
-- PicoChess: sequenced local file transport, purposely no socket or shell.
-- Inserted after local plugin_path has been declared in chessengine.
local incoming, outgoing = 1, 1
local transport_fault = false

local function session_file(prefix, sequence)
  return plugin_path .. "/../../" .. string.format("%s-%06d", prefix, sequence)
end

local function read_pico_line()
  if transport_fault or incoming > 999999 then return nil end
  local path = session_file("in", incoming)
  local f = io.open(path, "rb")
  if not f then return nil end
  local payload = f:read(16386) or ""
  f:close()
  os.remove(path)
  incoming = incoming + 1
  if #payload > 16384 then return nil end
  return payload:match("^([^\r\n%z]+)\r?\n$")
end

local function write_pico_line(line)
  if transport_fault or outgoing > 999999 then return end
  line = tostring(line):gsub("[\r\n%z]", " ")
  local final = session_file("out", outgoing)
  local draft = session_file("tmp-out", outgoing)
  local f = io.open(draft, "wb")
  if not f then transport_fault = true; emu.print_error("PicoChess bridge cannot write"); return end
  local written = f:write(line, "\n")
  local closed = f:close()
  if not written or not closed or not os.rename(draft, final) then
    transport_fault = true
    emu.print_error("PicoChess bridge cannot commit response")
    return
  end
  outgoing = outgoing + 1
end

local protocol = ""
local co = nil
local conth = nil
local quitting = false
local interface = nil
local board = nil
local game_started = false
local sel_started = false
local piece_get = false
local my_color = "B"
local ply = "W"
local piece_from = nil
local piece_to = nil
local prev_move = nil
local moved_since_position = false -- the machine sent a bestmove after the last "position" command
local game_over_sent = false -- "bestmove 0000" was sent for the machine's resignation or draw claim
local edit_open = false -- a replayed history left the machine in edit mode until the next 'go' (Set Pos)
local realtime_move_input = false -- the player's move is being entered at real time (artwork with sound)
local resigned = false       -- the machine resigned together with its move (interface.resigned()); answered on its next turn
local pos_count = {}         -- occurrences of each position (board + side to move) in this game, for threefold repetition
local turn_since = nil       -- emulated time when the machine's current turn began
local max_think = 0          -- the machine's longest move in this game (emulated seconds)
local scr = [[
  while true do
    _G.status = io.stdin:read("*line")
    if _G.status == nil then
      return "" -- stdin closed: end the thread
    end
    yield()
    if _G.status == "quit" then
      return "" -- a finished thread lets MAME exit
    end
  end
]]

-- talking machines stay throttled for smoother speech
local keep_throttled = {
  ivant = true, igor = true, chessac = true, schachak = true,
  vcc = true, vsc = true, csc = true, csce = true, gambitv = true,
  kishon = true, kishona = true, super9cc = true }

-- clones count as their parent (ivanto, cscet, avcc, vcca)
local function is_talker()
  local system = manager.machine.system
  return keep_throttled[system.name] or keep_throttled[system.parent] or false
end

local function describe_system()
  return manager.machine.system.description
end

local function board_reset()
  local throttle_state = manager.machine.video.throttled
  edit_open = false
  if not is_talker() then
    manager.machine.video.throttled = false
  end
  game_started = false
  resigned = false
  piece_get = false
  sel_started = false
  my_color = "B"
  ply = "W"
  piece_from = nil
  piece_to = nil
  prev_move = nil
  pos_count = {}
  max_think = 0
  manager.machine.video.frameskip = frskip

  board = {{ 3, 5, 4, 2, 1, 4, 5, 3 },
    {  6, 6, 6, 6, 6, 6, 6, 6 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    { -6,-6,-6,-6,-6,-6,-6,-6 },
    { -3,-5,-4,-2,-1,-4,-5,-3 }}

  -- FIXED: Pass the local tracking variables down into the child script's setup routine
  if interface.setup_machine then
    interface.setup_machine()
  end

  if rand_delay ~= 0 then
    emu.wait(math.random())
  end
  manager.machine.video.throttled = throttle_state
end

local function board_clear()
  game_started = false
  resigned = false
  piece_get = false
  sel_started = false
  my_color = "B"
  ply = "W"
  piece_from = nil
  piece_to = nil
  prev_move = nil
  pos_count = {}
  max_think = 0

  board = {{ 0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 },
    {  0, 0, 0, 0, 0, 0, 0, 0 }}
end

local function move_to_pos(move)
  local rows_idx = { a=1, b=2, c=3, d=4, e=5, f=6, g=7, h=8 }
  local x = rows_idx[move:sub(1, 1)]
  local y = tonumber(move:sub(2, 2))
  return {x = x, y = y}
end

local function promote_pawn(pos, piece, promotion)
  local sign = 1
  if board[pos.y][pos.x] < 0 then
    sign = -1
  end

  if     (piece == "q") then  board[pos.y][pos.x] = board[pos.y][pos.x] - (4 * sign)
  elseif (piece == "r") then  board[pos.y][pos.x] = board[pos.y][pos.x] - (3 * sign)
  elseif (piece == "b") then  board[pos.y][pos.x] = board[pos.y][pos.x] - (2 * sign)
  elseif (piece == "n") then  board[pos.y][pos.x] = board[pos.y][pos.x] - (1 * sign)
  end

  if interface.promote then
    emu.wait(0.5)
    if promotion then
      interface.promote(pos.x, pos.y, string.lower(piece))
    else
      interface.promote(pos.x, pos.y, string.upper(piece))
    end
  end
end

local function promotion_error(piece)
  if piece == piece:lower() and piece ~= "q" then
    local msg = "ERROR: Promotion to \"" .. piece:upper() .. "\" is not supported by '" .. module .. "'!"
    if prom_check then
      emu.print_error(msg)
    else
      manager.machine:popmessage(msg)
    end
  end
end

local function send_input(tag, mask, seconds)
  local port = manager.machine.ioport.ports[tag]
  if port == nil then
    error("send_input: no input port '" .. tag .. "'", 2)
  end
  local field = port:field(mask)
  if field == nil then
    error(string.format("send_input: port '%s' has no field for mask 0x%x", tag, mask), 2)
  end
  field:set_value(1)
  emu.wait(seconds * 2 / 3)
  field:set_value(0)
  emu.wait(seconds * 1 / 3)
end

local function sb_set_ui(tag, mask, state)
  local field = manager.machine.ioport.ports[tag .. ":UI"]:field(mask)
  if (field ~= nil) then
    field:set_value(state)
    emu.wait(0.5)
  end
end

local function sb_press_square(tag, seconds, x, y)
  sb_set_ui(tag, 0x0001, 1)
  send_input(tag .. ":RANK." .. tostring(y), 1 << (x - 1), seconds)
  sb_set_ui(tag, 0x0001, 0)
end

local function sb_promote(tag, x, y, piece)
  local mask = 0
  if     (string.lower(piece) == 'q') then  mask = 0x10
  elseif (string.lower(piece) == 'r') then  mask = 0x08
  elseif (string.lower(piece) == 'b') then  mask = 0x04
  elseif (string.lower(piece) == 'n') then  mask = 0x02
  end

  if board[y][x] < 0 or (board[y][x] == 0 and y == 8) then
    mask = mask << 6
  end

  send_input(tag .. ":SPAWN", mask, 0.09)
  
  -- Fetches the global output via the root device container proxy
  local root_device = manager.machine.devices[":"]
  local piece_ui_state = root_device and root_device:output("piece_ui0")
  
  if piece_ui_state and piece_ui_state:get() ~= 0 then
    sb_set_ui(tag, 0x0002, 1)
    send_input(tag .. ":RANK." .. tostring(y), 1 << (x - 1), 0.09)
    sb_set_ui(tag, 0x0002, 0)
  end
end

local function sb_remove_piece(tag, x, y)
  sb_set_ui(tag, 0x0002, 1)
  send_input(tag .. ":RANK." .. tostring(y), 1 << (x - 1), 0.09)
  sb_set_ui(tag, 0x0002, 0)
  send_input(tag .. ":UI", 0x0008, 0.09)  -- SensorBoard REMOVE
end

local function sb_select_piece(tag, seconds, x, y, event)
  if (event ~= "capture") then
    send_input(tag .. ":RANK." .. tostring(y), 1 << (x - 1), seconds)
  end
  if (event == "en_passant") then
    send_input(tag .. ":UI", 0x0008, seconds) -- SensorBoard REMOVE
  end
end

local function sb_move_piece(tag, x, y)
  sb_set_ui(tag, 0x0002, 1)
  sb_select_piece(tag, 0.09, x, y, "")
  sb_set_ui(tag, 0x0002, 0)
end

local function sb_clear_board(tag)
  send_input(tag .. ":UI", 0x0100, 0.09)  -- SensorBoard CLEAR
end

local function sb_reset_board(tag)
  send_input(tag .. ":UI", 0x0200, 0.09)  -- SensorBoard RESET
end

local function sb_rotate_board(tag)
  sb_set_ui(tag, 0x0002, 1)
  send_input(tag .. ":UI", 0x0200, 0.09)  -- SensorBoard RESET
  sb_set_ui(tag, 0x0002, 0)
end

local function sb_setup_board(tag, fen)
  if tag~="" then
    sb_clear_board(tag)
  end
  emu.wait(1)
  board_clear()
  local bd_tmp="pnbrqk KQRBNP"
  local sb_tmp="PNBRQKpnbrqk"
  local x=1
  local y=8
  local n=1
  local c=fen:sub(1,1)
  local z=0
  while (c~=" ") do
    if tonumber(c)~=nil and tonumber(c)>=1 and tonumber(c)<=8 then
      x=x+tonumber(c)
    elseif c=='/' then
      x=1
      y=y-1
    else
      z=bd_tmp:find(c)
      board[y][x]=z-7
      if tag~="" then
        z=sb_tmp:find(c)
        send_input(tag .. ":SPAWN", 0x01<<(z-1), 0.09)
        sb_move_piece(tag, x, y)
      end
      x=x+1
    end
    n=n+1
    c=fen:sub(n,n)
  end
  c=fen:sub(n+1,n+1)
  if c=="b" then
    my_color="W"
    ply="B"
  else
    my_color="B"
    ply="W"
  end
  emu.wait(1)
end

local function get_piece_id(x, y)
  if (board ~= nil) then
    return board[y][x]
  end
  return 0
end

local function get_move_type(fx, fy, tx, ty)
  if (fy == 1 and fx == 5 and ty == 1 and (tx == 3 or tx == 7) and get_piece_id(fx, fy) == 1) or
     (fy == 8 and fx == 5 and ty == 8 and (tx == 3 or tx == 7) and get_piece_id(fx, fy) == -1) then
    return "castling"

  elseif (fx ~= tx and fy == 5 and ty == 6 and get_piece_id(fx, fy) == 6 and get_piece_id(tx, ty) == 0) or
         (fx ~= tx and fy == 4 and ty == 3 and get_piece_id(fx, fy) == -6 and get_piece_id(tx, ty) == 0) then
    return "en_passant"

  elseif (get_piece_id(fx, fy) == 6 and ty == 8) or (get_piece_id(fx, fy) == -6 and ty == 1) then
    if (get_piece_id(tx, ty) ~= 0) then
      return "capture_promotion"
    else
      return "promotion"
    end

  elseif (get_piece_id(tx, ty) ~= 0) then
    return "capture"
  end

  return nil
end

local function recv_cmd()
  if quitting then
    return nil
  end
  return read_pico_line()
end

local function send_cmd(cmd)
  write_pico_line(cmd)
end

local function send_move(move)
  if turn_since then
    max_think = math.max(max_think, manager.machine.time:as_double() - turn_since)
  end
  prev_move = move
  moved_since_position = true
  if (protocol == "xboard") then
    send_cmd("move " .. move)
  elseif (protocol == "uci") then
    send_cmd("bestmove " .. move)
    lastpos = lastpos .. " " .. move
  end
end

local function position_key()
  local k = ply
  for y = 1, 8 do
    for x = 1, 8 do
      k = k .. "," .. board[y][x]
    end
  end
  return k
end

-- info lines from interface.show_info(): one format for all machines, as python-chess parses it in picochess:
-- "info depth <plies> score cp <centipawns, side to move> pv <legal UCI moves>"; unknown fields are left out
-- (an empty field logs an error and drops the value) and the pv stops at its first move that isn't legal

-- square attacked by the side whose pieces have the sign 'side' (1 White, -1 Black) on board b
local function attacked(b, x, y, side)
  local function at(px, py, ids)
    if px < 1 or px > 8 or py < 1 or py > 8 then return false end
    local p = b[py][px] * side
    for _, id in ipairs(ids) do
      if p == id then return true end
    end
    return false
  end
  if at(x - 1, y - side, { 6 }) or at(x + 1, y - side, { 6 }) then return true end
  for _, d in ipairs({ {1,2}, {2,1}, {2,-1}, {1,-2}, {-1,-2}, {-2,-1}, {-2,1}, {-1,2} }) do
    if at(x + d[1], y + d[2], { 5 }) then return true end
  end
  for dx = -1, 1 do
    for dy = -1, 1 do
      if (dx ~= 0 or dy ~= 0) and at(x + dx, y + dy, { 1 }) then return true end
    end
  end
  for _, d in ipairs({ {1,0,3}, {-1,0,3}, {0,1,3}, {0,-1,3}, {1,1,4}, {1,-1,4}, {-1,1,4}, {-1,-1,4} }) do
    local px, py = x + d[1], y + d[2]
    while px >= 1 and px <= 8 and py >= 1 and py <= 8 do
      local p = b[py][px] * side
      if p == d[3] or p == 2 then return true end
      if b[py][px] ~= 0 then break end
      px, py = px + d[1], py + d[2]
    end
  end
  return false
end

-- plays 'move' (UCI) for 'side' on board b and returns it when it is legal there (a promotion without the
-- piece letter becomes a queen promotion), else nil; 'last' = the previous move (for e.p.)
local function try_move(b, move, side, last)
  local fx, fy, tx, ty, promo = move:match("^([a-h])([1-8])([a-h])([1-8])([qrbn]?)$")
  if not fx then return nil end
  fx, fy, tx, ty = fx:byte() - 96, tonumber(fy), tx:byte() - 96, tonumber(ty)
  local p = b[fy][fx] * side
  local q = b[ty][tx] * side
  if p <= 0 or q > 0 or (fx == tx and fy == ty) then return nil end
  local dx, dy = tx - fx, ty - fy
  local ep = false
  if p == 6 then
    local start, last_rank = side == 1 and 2 or 7, side == 1 and 8 or 1
    if ty == last_rank and promo == "" then
      promo = "q"
      move = move .. promo
    elseif ty ~= last_rank and promo ~= "" then
      return nil
    end
    if dx == 0 and dy == side and q == 0 then
    elseif dx == 0 and dy == 2 * side and fy == start and q == 0 and b[fy + side][fx] == 0 then
    elseif math.abs(dx) == 1 and dy == side and q < 0 then
    elseif math.abs(dx) == 1 and dy == side and q == 0 and b[fy][tx] == -6 * side and
           (last == nil or last == string.char(tx + 96) .. (fy + 2 * side) .. string.char(tx + 96) .. fy) then
      ep = true
    else
      return nil
    end
  elseif promo ~= "" then
    return nil
  elseif p == 5 then
    if not ((math.abs(dx) == 1 and math.abs(dy) == 2) or (math.abs(dx) == 2 and math.abs(dy) == 1)) then return nil end
  elseif p == 1 and math.abs(dx) == 2 and dy == 0 and fx == 5 and fy == (side == 1 and 1 or 8) then
    local rx = dx > 0 and 8 or 1
    if b[fy][rx] * side ~= 3 then return nil end
    for x = math.min(fx, rx) + 1, math.max(fx, rx) - 1 do
      if b[fy][x] ~= 0 then return nil end
    end
    for x = fx, tx, dx > 0 and 1 or -1 do
      if attacked(b, x, fy, -side) then return nil end
    end
    b[fy][(fx + tx) // 2], b[fy][rx] = b[fy][rx], 0
  elseif p == 1 then
    if math.abs(dx) > 1 or math.abs(dy) > 1 then return nil end
  else
    local straight, diagonal = dx == 0 or dy == 0, math.abs(dx) == math.abs(dy)
    if (p == 3 and not straight) or (p == 4 and not diagonal) or (p == 2 and not straight and not diagonal) then return nil end
    local sx, sy = dx == 0 and 0 or dx // math.abs(dx), dy == 0 and 0 or dy // math.abs(dy)
    local x, y = fx + sx, fy + sy
    while x ~= tx or y ~= ty do
      if b[y][x] ~= 0 then return nil end
      x, y = x + sx, y + sy
    end
  end
  local captured = b[ty][tx]
  b[ty][tx], b[fy][fx] = b[fy][fx], 0
  if ep then b[fy][tx] = 0 end
  if promo ~= "" then b[ty][tx] = side * (({ q = 2, r = 3, b = 4, n = 5 })[promo]) end
  for y = 1, 8 do
    for x = 1, 8 do
      if b[y][x] == side and attacked(b, x, y, -side) then return nil end
    end
  end
  return move
end

local function format_info(info)
  if type(info) == "string" then
    -- older interfaces return the line itself: take its values apart
    local t = {}
    local words = {}
    for w in info:gmatch("%S+") do words[#words + 1] = w end
    local i = 1
    while i <= #words do
      local w = words[i]
      if w == "string" then
        return "info " .. table.concat(words, " ", i)
      elseif w == "score" and (words[i + 1] == "cp" or words[i + 1] == "mate") then
        if tonumber(words[i + 2]) then
          t[words[i + 1] == "cp" and "score" or "mate"] = words[i + 2]
          i = i + 1
        end
        i = i + 1
      elseif w == "depth" or w == "seldepth" then
        if tonumber(words[i + 1]) then
          t[w] = words[i + 1]
          i = i + 1
        end
      elseif w == "pv" then
        t.pv = {}
        while words[i + 1] and (words[i + 1]:match("^%l%d%l%d%l?$") or words[i + 1]:match("^[Oo0]%-?[Oo0]%-?[Oo0]?$")) do
          t.pv[#t.pv + 1] = words[i + 1]
          i = i + 1
        end
      end
      i = i + 1
    end
    info = t
  end
  local parts = {}
  local depth, seldepth = tonumber(info.depth), tonumber(info.seldepth)
  if depth and depth >= 1 then parts[#parts + 1] = "depth " .. math.floor(depth) end -- depth 0: before the first iteration
  if seldepth then parts[#parts + 1] = "seldepth " .. math.floor(seldepth) end
  if tonumber(info.mate) then
    parts[#parts + 1] = "score mate " .. math.floor(tonumber(info.mate))
  elseif tonumber(info.score) then
    parts[#parts + 1] = "score cp " .. math.floor(tonumber(info.score))
  end
  local pv = info.pv
  if type(pv) == "string" then
    local list = {}
    for w in pv:gmatch("%S+") do list[#list + 1] = w end
    pv = list
  end
  if type(pv) == "table" and board ~= nil then
    local b = {}
    for y = 1, 8 do
      b[y] = {}
      for x = 1, 8 do b[y][x] = board[y][x] end
    end
    local side, last = ply == "W" and 1 or -1, nil
    local moves = {}
    for _, m in ipairs(pv) do
      m = m:lower()
      local castle = m:gsub("%-", ""):gsub("0", "o")
      if castle == "oo" or castle == "ooo" then
        local r = side == 1 and "1" or "8"
        m = "e" .. r .. (castle == "oo" and "g" or "c") .. r
      end
      m = try_move(b, m, side, last)
      if not m then break end
      moves[#moves + 1] = m
      side, last = -side, m
    end
    if #moves > 0 then parts[#parts + 1] = "pv " .. table.concat(moves, " ") end
  end
  if #parts == 0 then return nil end
  return "info " .. table.concat(parts, " ")
end

-- a position seen twice with the other side to move is one move of the machine away: the machine may claim
-- the threefold repetition before making that move (the two boards differ on exactly a from and a to square)
local function repetition_by_move()
  local cur = {}
  for y = 1, 8 do
    for x = 1, 8 do
      cur[#cur + 1] = board[y][x]
    end
  end
  for k, c in pairs(pos_count) do
    if c >= 2 and k:sub(1, 1) ~= ply then
      local other, diff = {}, {}
      for v in k:gmatch(",(-?%d+)") do
        other[#other + 1] = tonumber(v)
      end
      for i = 1, 64 do
        if cur[i] ~= other[i] then
          diff[#diff + 1] = i
          if #diff > 2 then break end
        end
      end
      if #diff == 2 then
        local a, b = diff[1], diff[2]
        if (cur[a] ~= 0 and other[a] == 0 and cur[b] == 0 and other[b] == cur[a]) or
           (cur[b] ~= 0 and other[b] == 0 and cur[a] == 0 and other[a] == cur[b]) then
          return true
        end
      end
    end
  end
  return false
end

local function count_position()
  local k = position_key()
  pos_count[k] = (pos_count[k] or 0) + 1
end

local function make_move(move, reason, promotion)
  if reason ~= "_castling" and next(pos_count) == nil then
    count_position() -- the start position of this game
  end
  local from = move_to_pos(move:sub(1, 2))
  local to = move_to_pos(move:sub(3, 4))

  if interface.select_piece then
    if not piece_get then
      interface.select_piece(from.x, from.y, "get" .. reason)
      emu.wait(0.5)
    end
    if (move:len() >= 5) and interface.promote_special then
      interface.promote_special(move:sub(move:len())) -- some engines need at promotion the piece between from and to
    end
    if board[to.y][to.x] ~= 0 then
      interface.select_piece(to.x, to.y, "capture")
    end

    interface.select_piece(to.x, to.y, "put" .. reason)
  end

  piece_get = false
  sel_started = false

  -- castling
  if     (board[from.y][from.x] ==  1 and move == "e1g1") then make_move("h1f1", "_castling", false)
  elseif (board[from.y][from.x] ==  1 and move == "e1c1") then make_move("a1d1", "_castling", false)
  elseif (board[from.y][from.x] == -1 and move == "e8g8") then make_move("h8f8", "_castling", false)
  elseif (board[from.y][from.x] == -1 and move == "e8c8") then make_move("a8d8", "_castling", false)
  else
    -- next ply
    if (ply == "W") then
      ply = "B"
    else
      ply = "W"
    end
  end

  -- en passant
  if board[to.y][to.x] == 0 and board[from.y][from.x] == -6 and from.y == 4 and to.y == 3 and from.x ~= to.x and board[to.y + 1][to.x] == 6 then
    if interface.select_piece then
      interface.select_piece(to.x, to.y + 1, "en_passant")
      emu.wait(0.5)
    end
    board[to.y + 1][to.x] = 0
  elseif board[to.y][to.x] == 0 and board[from.y][from.x] == 6 and from.y == 5 and to.y == 6 and from.x ~= to.x and board[to.y - 1][to.x] == -6 then
    if interface.select_piece then
      interface.select_piece(to.x, to.y - 1, "en_passant")
      emu.wait(0.5)
    end
    board[to.y - 1][to.x] = 0
  end

  board[to.y][to.x] = board[from.y][from.x]
  board[from.y][from.x] = 0

  -- promotion
  if (move:len() >= 5) then
    promote_pawn(to, move:sub(move:len()), promotion)
  end

  if reason ~= "_castling" then
    count_position()
  end
end

-- interfaces call this instead of unthrottling the machine themselves,
-- so a player's move entered at real time stays at real time
local function accelerate_move_input()
  if not realtime_move_input then
    manager.machine.video.throttled = false
  end
end

-- With artwork and sound, enter the player's move at real time, so the machine's
-- key and square beeps (or speech) can be heard. Unthrottled, MAME drops that sound.
-- Headless runs, -sound none and history replays keep the fast entry.
local function enter_player_move(move)
  local options = manager.options.entries
  if edit_open or options["video"]:value() == "none" or options["sound"]:value() == "none" then
    return make_move(move, "", true)
  end

  local video = manager.machine.video
  local was_throttled, previous_rate = video.throttled, video.throttle_rate
  -- The throttle rate multiplies MAME's startup speed factor (per mille).
  video.throttle_rate = 1000 / video.speed_factor
  video.throttled = true
  realtime_move_input = true
  local ok, err = pcall(make_move, move, "", true)
  realtime_move_input = false
  video.throttle_rate = previous_rate
  video.throttled = was_throttled
  if not ok then
    error(err, 0)
  end
end

local function search_selected_piece()
  local active_fpos = 0
  local active_tpos = 0
  local board_sel = {}
  if (interface.is_selected) then
    for y=1,8 do
      for x=1,8 do
        board_sel[y*8 + x] = interface.is_selected(x, y)
        if board_sel[y*8 + x] and ((board[y][x] < 0 and ply == "B") or (board[y][x] > 0 and ply == "W")) then
          piece_from = {x = x, y = y}
          active_fpos = active_fpos + 1
        end
      end
    end
    if (piece_from ~= nil) then
      for y=1,8 do
        for x=1,8 do
          if board_sel[y*8 + x] and (board[y][x] == 0 or (board[y][x] < 0 and ply == "W") or (board[y][x] > 0 and ply == "B")) then
            piece_to = {x = x, y = y}
            active_tpos = active_tpos + 1
          end
        end
      end
    end
  end

  -- If there are more than 2 selections, something is wrong
  if active_tpos > 1 or active_fpos > 1 or (piece_from ~= nil and piece_to ~= nil and piece_from.x == piece_to.x and piece_from.y == piece_to.y) then
    piece_from = nil
    piece_to = nil
  end

  -- in some systems LEDs flash for a bit after the search is completed, wait for 1.5 seconds should allow thing to stabilize
  if (not sel_started and (piece_from or piece_to)) then
    sel_started = true
    emu.wait(1.5)
    piece_from = nil
    piece_to = nil
  end

  if not piece_get and piece_from ~= nil and piece_to == nil then
    piece_get = true
    if interface.select_piece then
      interface.select_piece(piece_from.x, piece_from.y, "get")
      emu.wait(0.5)
    end
  end

  if piece_to ~= nil and piece_from ~= nil then
    local rows = { "a", "b", "c", "d", "e", "f", "g", "h" }
    local move = rows[piece_from.x] .. tostring(piece_from.y)
    move = move .. rows[piece_to.x] .. tostring(piece_to.y)
    local need_promotion = (piece_to.y == 8 and board[piece_from.y][piece_from.x] == 6) or (piece_to.y == 1 and board[piece_from.y][piece_from.x] == -6)

    -- promotion
    if (need_promotion) then
      local new_type = "q"  -- default to Queen
      if interface.get_promotion then
        new_type = interface.get_promotion(piece_to.x, piece_to.y)
      end

      if (new_type ~= nil) then
        move = move .. new_type
        need_promotion = false
        send_move(move)
      end
    else
      send_move(move)
    end

    make_move(move, "", false)

    -- some machines show the promotion only after the pawn has been moved
    if (need_promotion) then
      local new_type = nil
      if interface.get_promotion then
        new_type = interface.get_promotion(piece_to.x, piece_to.y)
      end

      if (new_type == nil) then
        if interface.test_promotion then
          new_type = string.lower(interface.test_promotion(piece_to.x, piece_to.y)) -- test promotion piece after the move (interfaces return uppercase)
        else
          manager.machine:logerror(manager.machine.system.name .. " Unable to determine the promotion")
          new_type = "q"  -- default to Queen
        end
      end

      promote_pawn(piece_to, new_type, false)
      move = move .. new_type
      send_move(move)
    end
  end
end

local function send_options()
  local tag_default = ""
  local tag_min = " "
  local tag_max = " "

  if (protocol == "uci") then
    tag_default = "default "
    tag_min = " min "
    tag_max = " max "
  end

  for idx,opt in ipairs(interface.get_options()) do
    local opt_data = nil
    if     (#opt == 3 and opt[1] == "string") then opt_data = tag_default .. tostring(opt[3])
    elseif (#opt == 2 and opt[1] == "button") then opt_data = ''
    elseif (#opt == 5 and opt[1] == "spin")   then opt_data = tag_default .. tostring(opt[3]) .. tag_min .. tostring(opt[4]) .. tag_max .. tostring(opt[5])
    elseif (#opt == 3 and opt[1] == "check")  then
      if protocol == "uci" then
        opt_data = tag_default .. tostring(opt[3]:gsub("1", "true"):gsub("0", "false"))
      elseif protocol == "xboard" then
        opt_data = tag_default .. tostring(opt[3])
      end
    elseif (#opt == 4 and opt[1] == "combo")  then
      if protocol == "uci" then
        opt_data = tag_default .. tostring(opt[3]) .. " var " .. tostring(opt[4]):gsub("\t", " var ")
      elseif protocol == "xboard" then
        opt_data = tostring(opt[4]):gsub("%f[%w_]" .. tostring(opt[3]) .. "%f[^%w_]", "*" .. tostring(opt[3])):gsub("\t", " /// ")
      end
    end
    if (opt_data ~= nil) then
      if protocol == "uci" then
        send_cmd('option name ' .. tostring(opt[2]) .. ' type ' .. tostring(opt[1]) .. ' ' .. opt_data)
      elseif protocol == "xboard" then
        send_cmd('feature option="' .. tostring(opt[2]) .. ' -' .. tostring(opt[1]) .. ' ' .. opt_data .. '"')
      end
    else
      manager.machine:logerror("Invalid interface options '" .. tostring(opt[1]) .. " " .. tostring(opt[2]) .. "'")
    end
  end
end

-- views MAME generates for a screen, without artwork: "Screen 0 Standard (4:3)", "Screen 0 Pixel Aspect (4:3)"
local function is_plain_screen(view_name)
  return view_name:match("^Screen %d+ Standard ") ~= nil or view_name:match("^Screen %d+ Pixel Aspect ") ~= nil
end

-- Embedded MAME may exit without writing its native cfg. Keep the explicit
-- user-selected view name, independent of view ordering and native cfg.
local function artwork_choice_path()
  local pointer = io.open(plugin_path .. "/view-choice-path", "rb")
  if not pointer then return nil end
  local path = pointer:read("*a")
  pointer:close()
  if path == "" then return nil end
  return path
end

local function remember_artwork_choice(name)
  if type(name) ~= "string" or name == "" then return end
  local path = artwork_choice_path()
  if not path then return end
  local temporary = path .. ".tmp"
  local marker = io.open(temporary, "wb")
  if not marker then return end
  local wrote = marker:write(name)
  local closed = marker:close()
  if wrote and closed and os.rename(temporary, path) then return end
  os.remove(temporary)
end

-- The old empty marker suppressed automatic realistic preference. Never
-- override an explicit native cfg view on that legacy migration path.
local function native_artwork_view_saved(path)
  local cfg_path = path:gsub("%.pico%-artwork%-choice$", ".cfg")
  if cfg_path == path then return true end
  local cfg, _, errno = io.open(cfg_path, "rb")
  if not cfg then return errno ~= 2 end
  local data = cfg:read(1048577) or ""
  cfg:close()
  if #data > 1048576 then return true end
  return data:lower():match("<target%f[%W][^>]-[%s]view%s*=") ~= nil
end

local artwork_choice_restored = false
local function restore_artwork_choice()
  if artwork_choice_restored then return end
  local path = artwork_choice_path()
  if not path then artwork_choice_restored = true; return end
  local marker = io.open(path, "rb")
  if not marker then artwork_choice_restored = true; return end
  local name = marker:read("*a")
  marker:close()
  for _, target in pairs(manager.machine.render.targets) do
    if not target.hidden and #target.view_names > 0 then
      local names = target.view_names
      artwork_choice_restored = true
      if name == "" and module == "robotadv" and not native_artwork_view_saved(path) then
        -- One-time migration for the previously empty Robot Adversary marker.
        -- No default change for other machines; no arbitrary fuzzy matching.
        for _, preferred in ipairs({"Artwork by Luis - 3D Arm - PicoChess UCI", "Artwork by Luis - 3D Arm"}) do
          for i, current in ipairs(names) do
            if current == preferred then
              target.view_index = i
              remember_artwork_choice(target.view_names[target.view_index])
              return
            end
          end
        end
        return
      end
      if name and name ~= "" then
        for i, current in ipairs(names) do
          if current == name then target.view_index = i; return end
        end
      end
      return -- Missing/invalid name or another legacy empty marker: native selection stays.
    end
  end
end

local function artwork_view_count()
  for _, target in pairs(manager.machine.render.targets) do
    if not target.hidden then
      local count = 0
      for _, name in ipairs(target.view_names) do
        if not is_plain_screen(name) then count = count + 1 end
      end
      return count
    end
  end
  return 0
end

-- the next artwork view in the visible window; MAME saves the view in the machine's cfg file when it exits
local function next_view()
  for _, target in pairs(manager.machine.render.targets) do
    if not target.hidden then
      local names = target.view_names
      local count = #names
      local index = target.view_index
      for _ = 1, count - 1 do
        index = index % count + 1
        if not is_plain_screen(names[index]) then
          target.view_index = index
          remember_artwork_choice(target.view_names[target.view_index])
          return
        end
      end
      return
    end
  end
end

local function set_option(name, value)
  if (name == nil or value == nil) then
    return
  end

  if (string.lower(name) == "speed") then
    -- percent of real time; 0 = unthrottled (as -nothrottle); a throttle rate of 0 would freeze the machine
    local speed = tonumber(value) or 100
    -- MAME runs at speed factor (-speed) x throttle rate: drop the start factor so the option
    -- is the whole speed (a machine started with -speed 3.0 would run a 200% option at 600%)
    manager.machine.video.speed_factor = 1000
    if speed <= 0 then
      manager.machine.video.throttled = false
    else
      manager.machine.video.throttled = true
      manager.machine.video.throttle_rate = speed / 100.0
    end
  elseif (string.lower(name) == "view") then
    if string.lower(value) == "next" then
      next_view()
    end
  elseif (interface.set_option) then
    interface.set_option(string.lower(name), value)
  end
end

local function wait_for_go()
  -- Keep the emulated computer idle after synchronizing a position.  A UCI
  -- position command must not start a search; execute_uci_command("go") will
  -- assign the current ply to the emulated computer when Picochess asks it to
  -- move.
  if ply == "W" then
    my_color = "B"
  else
    my_color = "W"
  end
  piece_get = false
  piece_from = nil
  piece_to = nil
  sel_started = false
end

local function play_moves(old, new)
  local temp = new:sub((old:len()) + 2) .. " "
  local n = 0
  local move = ""
  local throttle_state = manager.machine.video.throttled
  if not is_talker() then
    manager.machine.video.throttled = false
  end
  if not edit_open then
    interface.edit_game(true)
  end
  while temp ~= "" do
    n = temp:find(" ")
    move = temp:sub(1,n-1)
    temp = temp:sub(n+1)
    make_move(move, "", true)
    lastpos = lastpos .. " " .. move
    piece_from = nil
    piece_to = nil
    sel_started = false
  end
  manager.machine.video.throttled = throttle_state
  manager.machine:popmessage("Game edit is complete!")
  -- Set Pos may replay a move stack without an immediate go: keep the machine
  -- in edit mode and idle. A player move is keyed in as part of the history;
  -- the next go leaves edit mode and starts the machine (close_edit).
  edit_open = true
  wait_for_go()
end

local function close_edit()
  local throttle_state = manager.machine.video.throttled
  if not is_talker() then
    manager.machine.video.throttled = false
  end
  interface.edit_game(false)
  edit_open = false
  manager.machine.video.throttled = throttle_state
  if interface.start_play then
    interface.start_play(false)
  end
  my_color = ply
  game_started = true
  sel_started = false
end

local execute_uci_command

-- FEN of the internal board; castling rights are not tracked, so they are not set
local function board_fen()
  local letters = { "k", "q", "r", "b", "n", "p" }
  local ranks = {}
  for y = 8, 1, -1 do
    local rank, empty = "", 0
    for x = 1, 8 do
      local p = board[y][x]
      if p == 0 then
        empty = empty + 1
      else
        if empty > 0 then
          rank = rank .. empty
          empty = 0
        end
        rank = rank .. (p > 0 and letters[p]:upper() or letters[-p])
      end
    end
    ranks[#ranks + 1] = rank .. (empty > 0 and empty or "")
  end
  return table.concat(ranks, "/") .. (ply == "W" and " w" or " b") .. " - - 0 1"
end

local function has_underpromotion(moves)
  for move in moves:gmatch("%S+") do
    if move:match("^%a%d%a%d[rbn]$") then
      return true
    end
  end
  return false
end

-- Machines that only promote to a queen can't take an underpromotion as a move. With
-- interface.setup_underpromotion they get the position after 'moves' through their position setup
-- instead, as for a new FEN. Picochess keeps the game, so only the machine's history is lost.
local function setup_after_moves(moves, cmd)
  local side, last = (ply == "W") and 1 or -1, nil
  for move in moves:gmatch("%S+") do
    if try_move(board, move, side, last) == nil then
      emu.print_error("ERROR: illegal move '" .. move .. "' in '" .. cmd .. "'")
      return
    end
    side, last = -side, move
  end
  ply = (side == 1) and "W" or "B"
  local fen = board_fen()
  if edit_open then
    interface.edit_game(false)
    edit_open = false
  end
  if not interface.no_soft_reset then
    manager.machine:soft_reset()
  end
  board_reset()
  execute_uci_command("position fen " .. fen)
  lastpos = cmd
end

function execute_uci_command(cmd)
  local m

  if cmd:match("^position ") ~= nil then
    moved_since_position = false
    game_over_sent = false
  end

  if cmd:match("^position fen ") ~= nil then
    if board == nil then
      board_reset()
    end
    m = cmd:find("moves ")
    if interface.set_pos then
      editmode = 0
      if game_started == false then
        local throttle_state = manager.machine.video.throttled
        manager.machine.video.throttled = false
        emu.wait(1)
        local tag=interface.set_pos(0)
        if tag:sub(1,7) == "ERROR: " then
          manager.machine.video.throttled = throttle_state
          emu.print_error(tag)
          editmode = -1
          send_cmd("bestmove ----")
          return
        else
          sb_setup_board(tag, cmd:sub(14))
          if ply == "B" then
            interface.set_pos(-1)
          else
            interface.set_pos(1)
          end
          emu.wait(1)
          manager.machine.video.throttled = throttle_state
          game_started = true
          if m ~= nil then
            lastpos = cmd:sub(1, m + 4)
          else
            lastpos = cmd .. " moves"
          end
          manager.machine:popmessage("Position setup is complete!")
        end
      end
      if m == nil then
        return
      end
    else
      emu.print_error("ERROR: 'Setup' mode is not supported by '" .. module .. "'!")
      editmode = -1
      send_cmd("bestmove ----")
      return
    end
  end
  if cmd == "uci" then
    manager.ui.show_fps = false
    protocol = cmd
    --send_cmd("id name " .. describe_system())
    -- capability markers parsed by picochess: pos = FEN setup, edit = history replay, info = engine info
    local features = {}
    if interface.set_pos then
      features[#features + 1] = "pos"
    end
    if interface.edit_game then
      features[#features + 1] = "edit"
    end
    if interface.show_pv_after_move or interface.show_info then
      features[#features + 1] = "info"
    end
    local l_opt = ""
    if #features > 0 then
      l_opt = " (" .. table.concat(features, "+") .. ")"
    end

    if interface.get_module then
      send_cmd("id name " .. interface.get_module() .. l_opt)
    else
      send_cmd("id name " .. describe_system() .. l_opt)
    end
    send_cmd("id year " .. manager.machine.system.year)

    send_cmd("option name Speed type spin default 100 min 0 max 10000")
    if interface.get_options then
      send_options()
    end

    local views = artwork_view_count()
    send_cmd("id picoartwork " .. (views > 0 and "yes" or "no"))
    if views > 1 then
      local cycle = io.open(plugin_path .. "/../../ui-view-cycle", "wb")
      if cycle then cycle:close() end
    end
    -- Close Android's startup-input gate before announcing UCI readiness.
    -- This callback cannot run until MAME has left its startup dialogs.
    local ready = io.open(plugin_path .. "/../../ui-ready", "wb")
    if ready then ready:close() end
    if module == "smondialb" then board_reset();send_cmd("uciok") else send_cmd("uciok");board_reset() end
  elseif cmd == "isready" then
    send_cmd("readyok")
  elseif cmd == "ucinewgame" then
    if rand_delay == 2 then
      rand_delay = 1
    end
    editmode = 0
    lastpos = "position startpos moves"
    if edit_open then
      interface.edit_game(false)
      edit_open = false
    end
    if game_started == true then
      if not interface.no_soft_reset then
        manager.machine:soft_reset()
      end
      board_reset()
    end
    if module == "robotadv" then
      board_reset()
    end
   
  elseif cmd == "quit" then
    quitting = true
    manager.machine:exit()
  elseif cmd:match("^go") ~= nil then
    -- Reset both lock flags for the new search query loop
    if interface then 
      interface.move_found = false 
      interface.lock_print = false
    end

    if rand_delay == 1 then
      emu.wait(math.random())
      rand_delay = 2
    end
    if board == nil then
      board_reset()
    end
    if editmode == -1 then
      editmode = 0
      return
    elseif edit_open then
      close_edit()
    elseif interface.ignore_late_go and moved_since_position then
      -- the machine answered the last position on its own before this 'go' arrived;
      -- start_play would make it move again, for the other side
      return
    elseif game_started == false or my_color ~= ply then
      if interface.start_play then
        interface.start_play(not game_started)
      end
      my_color = ply
      game_started = true
      sel_started = false
    end
  elseif cmd:match("^setoption name ") ~= nil then
    local opt_name, opt_val = string.match(cmd:sub(16), '(.+) value (.+)')
    if     (string.lower(opt_val) == "true" ) then opt_val = "1"
    elseif (string.lower(opt_val) == "false") then opt_val = "0"
    end
    set_option(opt_name, opt_val)
  elseif cmd:match("^position startpos moves ") ~= nil or
         cmd:match("^position fen .+ moves ") ~= nil then
    if board == nil then
      board_reset()
    end
    game_started = true
    local last_move = ""
    for i in string.gmatch(cmd, "%S+") do
      last_move = i
    end
    local new_moves = cmd:sub(lastpos:len() + 2)
    if cmd:len() > lastpos:len() and interface.setup_underpromotion and has_underpromotion(new_moves) then
      setup_after_moves(new_moves, cmd)
    elseif cmd:len() > lastpos:len() + 6 then
      if interface.edit_game then
        play_moves(lastpos, cmd)
        return
      else
        emu.print_error("ERROR: 'Edit' mode is not supported by '" .. module .. "'!")
        editmode = -1
        send_cmd("bestmove ----")
        return
      end
    -- Repeating an identical UCI position must be a no-op. This happens when
    -- Picochess sets up a PGN position and python-chess sends the same position
    -- again immediately before go.
    elseif (cmd == lastpos or last_move == prev_move) then
      if not edit_open then
        my_color = ply
        sel_started = false
        if interface.start_play then
          interface.start_play(not game_started)
        end
      end
    else
      if move_delay > 0 then
        emu.wait(move_delay*math.random())
      end
      enter_player_move(last_move)
      lastpos = lastpos .. " " .. last_move
      piece_from = nil
      piece_to = nil
      sel_started = false
      if edit_open then
        wait_for_go()
      end
    end
  elseif cmd == "stop" then
    if game_started == true and my_color == ply and not edit_open then
      if interface.stop_play then
        interface.stop_play()
      elseif interface.start_play then
        interface.start_play(not game_started)
      end
    end
  else
    manager.machine:logerror("Unhandled UCI command '" .. cmd .. "'")
  end
end

local function execute_xboard_command(cmd)
  local dummy = 1
end

local info_since = 0 -- emulated time of the last interface.show_info() call with interface.info_every

local function send_info()
  local info = interface.show_info(ply == my_color, ply)
  if info ~= nil then
    info = format_info(info)
    if info then
      send_cmd(info)
    end
  end
end

local function update()
  repeat
    local command = recv_cmd()

    if edit_num > 0 then
      loop_num = loop_num + 1
      if loop_num > edit_num or command == "go" then
        if edit_num > 1 then
          manager.machine:popmessage("Game edit is complete!")
        end
        edit_num = -1
      end
    elseif setupmode > 0 and setupmode < 3 then
      setupmode = setupmode + 1
    end

    if (command ~= nil) then
      if (command == "uci" or command == "xboard") then
        protocol = command
      end

      if protocol == "uci" then
        local throttle_state = manager.machine.video.throttled
        if not is_talker() then
          manager.machine.video.throttled = false
        end
        
        -- Modern Protected Call (pcall) to catch interface structural errors gracefully
        local success, err = pcall(execute_uci_command, command)
        if not success then
          emu.print_error("[LUA INTERFACE ERROR] " .. tostring(err))
          if module == "smondialb" and tostring(err):find("[SMONDIALB FIRMWARE]",1,true) then
            send_cmd("info string " .. tostring(err))
            quitting = true
            manager.machine:exit()
            return
          end
        end
        if command == "ucinewgame" then
          command = nil
        end
        -- a speed option sets the throttle itself; restoring the old state would undo max (or a change from max)
        if not (command and command:lower():match("^setoption name speed ")) then
          manager.machine.video.throttled = throttle_state
        end
      elseif protocol == "xboard" then
        execute_xboard_command(command)
        if command == "new" then
          command = nil
        end
      end

      emu.wait(0.1)
    end
  until command == nil

  -- search for a new move
  if ply == my_color then
    if not turn_since then
      turn_since = manager.machine.time:as_double()
    end
    search_selected_piece()
    -- the machine resigned or claimed a draw (interface.game_over() reads its display or LEDs):
    -- "bestmove 0000" lets the GUI end the game
    if (interface.game_over or resigned) and game_started and not game_over_sent and ticker % 100 == 0 then
      if resigned or interface.game_over() then
        resigned = false
        game_over_sent = true
        send_cmd("bestmove 0000")
      end
    end
    -- threefold repetition: many machines claim it silently and stop; once the machine has been quiet for
    -- twice its longest move of the game (at least 30 s), "bestmove 0000" lets the GUI end the game as a draw
    local seen = game_started and not game_over_sent and ticker % 100 == 0 and pos_count[position_key()] or 0
    if (seen >= 3 or (seen == 2 and repetition_by_move())) and
       manager.machine.time:as_double() - turn_since > math.max(30, 2 * max_think) then
      game_over_sent = true
      send_cmd("bestmove 0000")
    end
  else
    turn_since = nil
    -- some machines play their move and resign at the same time; the sign may be gone by their next turn
    if interface.resigned and game_started and ticker % 100 == 0 and interface.resigned() then
      resigned = true
    end
  end
  
  -- Info display (evaluation, best move) updated periodically
  if ticker >= 500 then
    ticker = 0
    if ply ~= my_color then
      if interface.show_pv_after_move_emu then
        interface.show_pv_after_move_emu()
      end
    else
      if interface.show_pv_after_move_player then
        interface.show_pv_after_move_player()
      end
    end
    
  else
    ticker = ticker + 1
  end

  -- every 10 s of emulated time (the ticks come at very different rates per driver); interfaces that read
  -- the info without pressing keys can set a shorter interface.info_every
  if interface.show_info then
    local now = manager.machine.time:as_double()
    if now - info_since >= (interface.info_every or 10) then
      info_since = now
      send_info()
    end
  end
end

local function load_interface(name)
  local env = { machine = manager.machine, send_input = send_input, get_piece_id = get_piece_id, output = manager.machine.output, ioport = manager.machine.ioport, get_move_type = get_move_type, load_interface = load_interface, emu = emu,
      sb_select_piece = sb_select_piece, sb_move_piece = sb_move_piece, sb_press_square = sb_press_square, sb_promote = sb_promote, promotion_error = promotion_error,
      sb_remove_piece = sb_remove_piece, sb_clear_board = sb_clear_board, sb_reset_board = sb_reset_board, sb_rotate_board = sb_rotate_board, sb_set_ui = sb_set_ui,
      accelerate_move_input = accelerate_move_input,
      pairs = pairs, ipairs = ipairs, tostring = tostring, tonumber = tonumber, string = string, math = math, print = _G.print }

  -- Only the actual Super Mondial B firmware acknowledgement uses these.
  if manager.machine.system.name == "smondialb" and name == "smondial" then
    env.pcall = pcall
    env.error = error
  end
  local func = loadfile(plugin_path .. "/interfaces/" .. name .. ".lua", "t", env)
  if func then
    return func()
  end
  return nil
end

function exports.set_folder(path)
  plugin_path = path
end

function exports.startplugin()
  -- The external app can be paused or killed. This dedicated session
  -- self-terminates when emulation next runs beyond its bounded lease.
  local bridge_deadline = os.time() + 160
  local last_lease_check = 0
  local function closed()
    local f = io.open(plugin_path .. "/../../closed", "wb")
    if f then f:write("closed"); f:close() end
  end
  exports._stop_subscription = emu.add_machine_stop_notifier(closed)
  emu.register_periodic(function()
    local now = os.time()
    if now == last_lease_check then return end
    last_lease_check = now
    local lease = io.open(plugin_path .. "/../../lease", "rb")
    if lease then
      local updated = tonumber(lease:read(32))
      lease:close()
      if updated then bridge_deadline = updated + 75 end
    end
    if not quitting and now >= bridge_deadline then
      quitting = true
      manager.machine:exit()
    end
  end)

  -- Keep the reset subscription alive; initialize lazily as well if a
  -- MAME variant has already fired its first reset before plugin startup.
  local function initialize_interface()
    if interface then return true end
    local machine = manager.machine
    if not machine or machine.phase ~= "running" then return false end
    local system = machine.system
    if not system or not system.name then return false end
    module = system.name
    interface = load_interface(module)
    if not interface and system.parent and system.parent ~= "" then
      interface = load_interface(system.parent)
    end
    if not interface then
      emu.print_error("Error: missing interface for " .. module)
      quitting = true
      manager.machine:exit()
      return false
    end
    return true
  end
  exports._reset_subscription = emu.add_machine_reset_notifier(initialize_interface)

  -- Optional independent Novag mechanical audio. Missing/failed bridge never blocks UCI.
  local mechanical_chunk=loadfile(plugin_path .. "/novag_mechanical.lua")
  if mechanical_chunk then
    local registered, registration_error=pcall(function()
    local ok, factory=pcall(mechanical_chunk)
    if ok and type(factory)=="function" then
      local mechanical=factory(plugin_path .. "/../..")
      exports._mechanical_frame=emu.add_machine_frame_notifier(function()
        local ok,err=pcall(mechanical.frame,manager.machine)
        if not ok then mechanical.clear() end
      end)
      exports._mechanical_stop=emu.add_machine_stop_notifier(mechanical.clear)
      exports._mechanical_pause=emu.add_machine_pause_notifier(mechanical.clear)
      exports._mechanical_reset=emu.add_machine_reset_notifier(mechanical.clear)
      if emu.add_machine_post_load_notifier then
        exports._mechanical_load=emu.add_machine_post_load_notifier(mechanical.clear)
      end
    end
    end)
    if not registered then emu.print_error("[NOVAG OPTIONAL AUDIO] "..tostring(registration_error)) end
  end
  local artwork_update
  do
    local chunk = loadfile(plugin_path .. "/artwork_board.lua")
    if chunk then
      local ok, factory = pcall(chunk)
      if ok and type(factory) == "function" then
        local marker = io.open(plugin_path .. "/prefer-realistic-artwork", "rb")
        if marker then marker:close() end
        artwork_update = factory(marker ~= nil, plugin_path .. "/../..")
      end
    end
  end
  emu.register_periodic(function()
    if quitting or not initialize_interface() then return end
    -- The sound property can throw: on machines without audio, and also on the
    -- first call, before MAME has created its sound manager. Keep trying, or
    -- unthrottled key presses are heard as sped-up sound.
    -- Sound is optional; the UCI mailbox is not.
    pcall(function()
      local sound = manager.machine.sound
      if sound then
        local silent = not manager.machine.video.throttled
        if sound.system_mute ~= silent then sound.system_mute = silent end
      end
    end)
    -- Restore only once when the artwork target exists, before any board/view update.
    local restored, restore_error = pcall(restore_artwork_choice)
    if not restored then
      artwork_choice_restored = true
      emu.print_error("[PICOCHESS ARTWORK CHOICE] " .. tostring(restore_error))
    end
    if artwork_update then
      local ok, err = pcall(artwork_update, manager.machine, board)
      if not ok then
        emu.print_error("[PICOCHESS ARTWORK] " .. tostring(err))
        artwork_update = nil
      end
    end
    if (co == nil or coroutine.status(co) == "dead") and not manager.machine.paused then
      co = coroutine.create(update)
      local ok, err = coroutine.resume(co)
      if not ok then
        emu.print_error("[PICOCHESS UCI] " .. tostring(err))
      end
    end
  end)
end

return exports
