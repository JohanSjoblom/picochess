#!/bin/sh
# DGT Bluetooth proof of concept: PicoChess's DgtBoard against an emulated DGT_BT board.
# btvirt creates two linked virtual controllers: hci0 stays with bluetoothd for PicoChess,
# hci1 is taken over by the Bumble board. Each round starts the harness as a systemd unit
# and stops it the way `systemctl restart picochess` would (the whole cgroup is killed).
# Run as the test user: sudo sh vm_run.sh
set -eu
: "${SUDO_USER:?run with sudo as the test user}"
DIR=$(cd "$(dirname "$0")" && pwd)
VENV=${VENV:-/opt/dgt-bt-poc/venv}
failures=0

stop_all() { systemctl stop poc-harness poc-board poc-btvirt 2>/dev/null || true; }
trap stop_all EXIT
stop_all

modprobe hci_vhci
systemd-run --quiet --unit=poc-btvirt --collect btvirt -l2
for _ in $(seq 40); do
    [ "$(btmgmt info 2>/dev/null | grep -c '^hci')" -ge 2 ] && break
    sleep 0.5
done
btmgmt info | grep '^hci'
[ "$(btmgmt info | grep -c '^hci')" -eq 2 ] || { echo "FAIL: expected exactly two controllers"; exit 1; }

sleep 2  # let bluetoothd see both controllers; dgt_bt_board.py brings hci1 down itself
systemd-run --quiet --unit=poc-board --collect "$VENV/bin/python" "$DIR/dgt_bt_board.py" --hci 1
sleep 3

harness_log() {
    journalctl -o cat _SYSTEMD_INVOCATION_ID="$(systemctl show -p InvocationID --value poc-harness)" 2>/dev/null
}

round() {
    echo "=== round $1: $2"
    systemd-run --quiet --unit=poc-harness --collect -p User="$SUDO_USER" \
        "$VENV/bin/python" "$DIR/harness.py" --timeout 150
    result=FAIL
    for _ in $(seq 160); do
        if harness_log | grep -q "HARNESS OK"; then result=PASS; break; fi
        harness_log | grep -q "HARNESS TIMEOUT" && break
        systemctl is-active --quiet poc-harness || break
        sleep 1
    done
    harness_log | grep -E "BT found|BT pairing|pair|rfcomm|board connected|board version|raw fen|HARNESS|Traceback" | tail -15
    echo "=== round $1: $result"
    [ "$result" = PASS ] || failures=$((failures + 1))
}

after_stop() {
    echo "--- after stop: rfcomm processes / devices"
    pgrep -a rfcomm || echo "(no rfcomm process)"
    rfcomm -a 2>/dev/null || true
    ls -l /dev/rfcomm123 2>/dev/null || echo "(no /dev/rfcomm123)"
}

round 1 "fresh start: discovery, pairing, rfcomm, handshake"
systemctl stop poc-harness
after_stop
round 2 "service-style restart (cgroup stopped, then started again)"
systemctl kill -s KILL poc-harness 2>/dev/null || true
sleep 1
after_stop
round 3 "restart after a crash (SIGKILL)"
echo "--- board emulator log (tail)"
journalctl -o cat -u poc-board -n 15 --no-pager
echo "=== summary: $failures of 3 round(s) failed"
[ "$failures" -eq 0 ]
