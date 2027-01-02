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
