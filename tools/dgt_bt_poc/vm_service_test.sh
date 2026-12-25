#!/bin/sh
# Full-service check for issue #573: switch board-type by editing picochess.ini and
# restarting picochess.service (no OS reboot) against the emulated DGT boards.
# Run as the test user after vm_service_setup.sh: sudo sh vm_service_test.sh [bt|usb|all]
set -u
MODE=${1:-bt}
DIR=$(cd "$(dirname "$0")" && pwd)
VENV=${VENV:-/opt/dgt-bt-poc/venv}
. "$DIR/vm_board_checks.sh"
PICO=/opt/picochess
INI=$PICO/picochess.ini
LOG=$PICO/logs/picochess.log
RUN_DIR=$PICO/logs/vm_service_test/$(date +%Y%m%d-%H%M%S)
step=before
START_FEN='raw fen \[rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR\]'
failures=0

set_ini() {
    if grep -q "^$1 *=" "$INI"; then sed -i "s|^$1 *=.*|$1 = $2|" "$INI"; else echo "$1 = $2" >> "$INI"; fi
    chown "$SUDO_USER:$SUDO_USER" "$INI"  # sed -i as root would leave it root-owned
}

# Keeps each step's logs in $RUN_DIR/<step>, so a later step cannot wipe the evidence.
archive_logs() {  # mv|cp
    mkdir -p "$RUN_DIR/$step"
    for f in "$LOG" "$LOG".*; do [ -e "$f" ] && "$1" "$f" "$RUN_DIR/$step/"; done
}

# stop + archive logs + start is what `systemctl restart` does, with a fresh log to grep.
restart_pico() {  # step name
    systemctl stop picochess
    archive_logs mv  # PicoChess recreates the log as its own user
    step=$1
    systemctl start picochess || return 1
    if [ "$bt_isolated" = 1 ]; then check_bt_stopped || return 1; fi
}

wait_log() {  # pattern seconds
    for _ in $(seq "$2"); do
        grep -q "$1" "$LOG" 2>/dev/null && return 0
        sleep 1
    done
    return 1
}

web_code() {
    for _ in $(seq 60); do
        code=$(curl -s -o /dev/null -w "%{http_code}" http://localhost/ || true)
        [ "$code" = 200 ] && break
        sleep 1
    done
    echo "$code"
}

rfcomm_state() {
    procs=$(pgrep -c -x rfcomm || true)
    dev=$([ -e /dev/rfcomm123 ] && echo present || echo absent)
    echo "rfcomm processes=$procs /dev/rfcomm123=$dev"
}

check() {  # name result
    echo "[$2] $1"
    [ "$2" = PASS ] || failures=$((failures + 1))
}

expect_board() {  # step name [device]
    dev=${2:-/dev/rfcomm123}
    if wait_log "board connected to $dev" 120 && wait_log "$START_FEN" 30; then r=PASS; else r=FAIL; fi
    grep -E "BT found device|BT pairing successful|BT already paired|board connected to|board version" "$LOG" | sed 's/^/    /' | head -6
    check "$1: board connected on $dev, start position read" "$r"
    [ "$(web_code)" = 200 ] && r=PASS || r=FAIL
    check "$1: web server answers" "$r"
    echo "    $(rfcomm_state)"
}

expect_no_board() {  # step name
    wait_log "no eboard mode" 60 && r=PASS || r=FAIL
    check "$1: started in no-eboard mode" "$r"
    sleep 15
    if grep -qE "BT found device|board connected to" "$LOG"; then r=FAIL; else r=PASS; fi
    check "$1: no board connection attempted" "$r"
    [ "$(web_code)" = 200 ] && r=PASS || r=FAIL
    check "$1: web server answers" "$r"
    s=$(rfcomm_state)
    echo "    $s"
    case "$s" in *"processes=0 "*absent) r=PASS ;; *) r=FAIL ;; esac
    check "$1: no rfcomm left from the previous board" "$r"
}

cleanup() {
    begin_cleanup
    systemctl stop poc-usb-board || result=1
    restore_bt
    return "$result"
}

save_bt_state
set_ini log-level debug

if [ "$MODE" != usb ]; then
echo "=== A: board-type = dgt, service restart"
set_ini board-type dgt
restart_pico A || exit 1
expect_board A

echo "=== B: dgt -> noeboard, service restart"
set_ini board-type noeboard
restart_pico B || exit 1
expect_no_board B

echo "=== C: noeboard -> dgt, service restart"
set_ini board-type dgt
restart_pico C || exit 1
expect_board C

echo "=== D: restarts in quick succession, the last one in the middle of the BT handshake"
restart_pico D-early || exit 1
sleep 2
systemctl restart picochess
sleep 4
restart_pico D || exit 1
expect_board D
fi

if [ "$MODE" != bt ]; then
echo "=== USB: emulated DGT USB board (dummy_hcd CDC-ACM gadget); BT board isolated"
isolate_bt
systemd-run --quiet --unit=poc-usb-board --collect "$VENV/bin/python" "$DIR/dgt_usb_board.py" || exit 1
for _ in $(seq 20); do ls /dev/ttyACM* >/dev/null 2>&1 && break; sleep 0.5; done
echo "    host side: $(ls /dev/ttyACM* 2>/dev/null) ($(udevadm info -q property -n /dev/ttyACM0 2>/dev/null | grep -E '^ID_MODEL=' ))"

echo "=== U1: board-type = dgt, service restart, USB board present"
set_ini board-type dgt
restart_pico U1 || exit 1
expect_board U1 /dev/ttyACM

echo "=== U2: cable pulled while PicoChess runs, then plugged back"
"$VENV/bin/python" "$DIR/dgt_usb_board.py" unplug || exit 1
sleep 8
[ -e /dev/ttyACM0 ] && r=FAIL || r=PASS
check "U2: /dev/ttyACM0 gone after unplug" "$r"
grep -m1 "MSG_DGT_NO_EBOARD_ERROR" "$LOG" | sed 's/^/    loss shown: /'
log_mark=$(wc -l < "$LOG") || exit 1
"$VENV/bin/python" "$DIR/dgt_usb_board.py" plug || exit 1
r=FAIL
for _ in $(seq 60); do
    usb_handshake "$LOG" "$log_mark" && { r=PASS; break; }
    sleep 1
done
tail -n +"$((log_mark + 1))" "$LOG" | grep "board connected to\|board version" | tail -2 | sed 's/^/    /'
check "U2: PicoChess reconnects and handshakes again after the cable is back" "$r"

echo "=== U3: service restart with the USB board present"
restart_pico U3 || exit 1
expect_board U3 /dev/ttyACM

cleanup || exit 1
fi

archive_logs cp
echo "=== summary: $failures failure(s); logs per step in $RUN_DIR"
[ "$failures" -eq 0 ]
