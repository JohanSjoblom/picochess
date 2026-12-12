#!/bin/sh
# Bluetooth LE e-boards against an installed picochess.service: ChessLink, Chessnut and iChessOne
# emulated by ble_eboard.py on btvirt's second controller. Each board connects, plays e2e4 and must
# receive the LEDs of the engine's reply. Restores board-type and the DGT_BT board afterwards
# (PicoChess pairs that board again).
# Run as the test user after vm_service_setup.sh: sudo sh vm_ble_test.sh [chesslink|chessnut|ichessone|all]
set -u
BOARDS=${1:-all}
[ "$BOARDS" = all ] && BOARDS="chesslink chessnut ichessone"
DIR=$(cd "$(dirname "$0")" && pwd)
VENV=${VENV:-/opt/dgt-bt-poc/venv}
PICO=/opt/picochess
INI=$PICO/picochess.ini
LOG=$PICO/logs/picochess.log
RUN_DIR=$PICO/logs/vm_ble_test/$(date +%Y%m%d-%H%M%S)
UNIT=poc-ble-board
step=before
failures=0

set_ini() {
    if grep -q "^$1 *=" "$INI"; then sed -i "s|^$1 *=.*|$1 = $2|" "$INI"; else echo "$1 = $2" >> "$INI"; fi
    chown "$SUDO_USER:$SUDO_USER" "$INI"  # sed -i as root would leave it root-owned
}

archive_logs() {  # mv|cp
    mkdir -p "$RUN_DIR/$step"
    for f in "$LOG" "$LOG".*; do [ -e "$f" ] && "$1" "$f" "$RUN_DIR/$step/"; done
}

restart_pico() {  # step name
    systemctl stop picochess
    archive_logs mv
    step=$1
    systemctl start picochess
}

wait_for() {  # command seconds
    for _ in $(seq "$2"); do
        sh -c "$1" && return 0
        sleep 1
    done
    return 1
}

check() {  # name result
    echo "[$2] $1"
    [ "$2" = PASS ] || failures=$((failures + 1))
}

# The fake boards reuse hci1's address, the address of the DGT_BT board. Links to it can outlive
# the board process, and once the DGT_BT board is paired, bluetoothd connects to the address by
# itself and holds the only LE link. Drop the links and bluetoothd's record before each board;
# PicoChess pairs the DGT_BT board again afterwards.
forget_address() {  # address
    # btmgmt disconnect gets no answer for a link whose peer is gone; powering hci0 off drops them all.
    timeout 10 btmgmt --index 0 power off >/dev/null 2>&1
    systemctl restart bluetooth  # powers hci0 on again
    sleep 2
    timeout 10 bluetoothctl remove "$1" >/dev/null 2>&1
}

config_file() {
    case "$1" in
        chesslink) echo chess_link_config.json ;;
        chessnut) echo chessnut_config.json ;;
        ichessone) echo ichessone_config.json ;;
    esac
}

old_board_type=$(sed -n 's/^board-type *= *//p' "$INI")
set_ini log-level debug

# Masked, not just stopped: picochess.service would start it again through Wants=.
systemctl mask --runtime --quiet dgt-bt-board
systemctl stop dgt-bt-board

n=0
for board in $BOARDS; do
    n=$((n + 1))
    echo "=== L$n: board-type = $board, emulated board plays e2e4"
    # PicoChess first, and on its own: while it stops, its driver keeps reconnecting to the board's
    # address, which would take the next board's address or keep hci1 busy.
    systemctl stop picochess
    systemctl stop "$UNIT" 2>/dev/null
    systemctl reset-failed "$UNIT" 2>/dev/null
    since=$(date '+%Y-%m-%d %H:%M:%S')  # the unit name is reused: read only this board's lines
    board_log="journalctl -u $UNIT -o cat --since '$since'"
    systemd-run --quiet --unit="$UNIT" --collect "$VENV/bin/python" "$DIR/ble_eboard.py" \
        --board "$board" --hci 1 --moves e2e4 --move-delay 8
    wait_for "$board_log | grep -q 'advertising on hci1'" 30
    addr=$(sh -c "$board_log" | sed -n 's/.*advertising on hci1 (\([0-9A-F:]*\).*/\1/p' | tail -1)
    forget_address "$addr"

    # Scanning for the board fails on btvirt (bluepy 1.3.0 gets no answer to the scan stop), so
    # the board's address goes into the driver's own config file.
    cfg=$PICO/$(config_file "$board")
    [ -e "$cfg" ] && mv "$cfg" "$cfg.vm_ble_test"
    addr_lc=$(echo "$addr" | tr A-F a-f)
    if [ "$board" = chesslink ]; then  # ChessLink uses a saved address only together with its transport
        printf '{"transport": "eboard.chesslink.chess_link_bluepy", "address": "%s", "btle_iface": 0, ' "$addr_lc" > "$cfg"
        printf '"orientation": true, "autodetect": true}\n' >> "$cfg"
    else
        printf '{"address": "%s", "btle_iface": 0}\n' "$addr_lc" > "$cfg"
    fi
    chown "$SUDO_USER:$SUDO_USER" "$cfg"
    set_ini board-type "$board"
    restart_pico "L$n-$board"

    wait_for "grep -qs 'Connected to .* at $addr_lc' $LOG" 60 && r=PASS || r=FAIL
    check "L$n: $board connected over BLE" "$r"
    wait_for "grep -qs 'user move \[e2e4\]' $LOG" 60 && r=PASS || r=FAIL
    check "L$n: e2e4 made on the board is the user's move" "$r"
    wait_for "$board_log | grep -q 'led on'" 60 && r=PASS || r=FAIL
    check "L$n: the engine's reply reaches the board's LEDs" "$r"
    echo "    bluepy-helper: $(ps -eo user=,args= | awk '/[b]luepy-helper/ {print $1, $2; exit}')"
    mkdir -p "$RUN_DIR/$step"
    sh -c "$board_log" > "$RUN_DIR/$step/board.log"

    rm -f "$cfg"
    [ -e "$cfg.vm_ble_test" ] && mv "$cfg.vm_ble_test" "$cfg"
done

systemctl stop picochess
systemctl stop "$UNIT" 2>/dev/null
archive_logs cp
set_ini board-type "$old_board_type"
forget_address "$addr"
systemctl unmask --runtime --quiet dgt-bt-board
systemctl start dgt-bt-board
restart_pico restore
if [ "$old_board_type" = dgt ]; then
    wait_for "grep -qs 'board connected to /dev/rfcomm' $LOG" 120 && r=PASS || r=FAIL
    check "restore: the DGT_BT board connects again" "$r"
fi
archive_logs cp
echo "=== summary: $failures failure(s); logs per step in $RUN_DIR"
[ "$failures" -eq 0 ]
