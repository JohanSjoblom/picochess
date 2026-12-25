#!/bin/sh
# Offline regression checks for #672. No root privileges or running services needed.
set -eu
. "$(dirname "$0")/vm_board_checks.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

expect() {
    if "$@"; then actual=pass; else actual=fail; fi
    if [ "$actual" != "$expected" ]; then
        echo "Expected $expected, got $actual for $*" >&2
        return 1
    fi
}

usb_case() {
    expected=$1
    shift
    printf '%s\n' "$@" > "$tmp/log"
    expect usb_handshake "$tmp/log" 0
}

usb='board connected to /dev/ttyACM0'
bt='board connected to /dev/rfcomm123'
version='board version 3.10'
usb_case pass "$usb" "$version"
usb_case fail "$usb" "$bt" "$version"
usb_case pass "$usb" MSG_DGT_NO_EBOARD_ERROR "$version"  # the queued spinner can be logged late
usb_case fail "$usb" EVT_BOARD_CONNECTION_LOST "$version"
usb_case pass "$usb" EVT_BOARD_CONNECTION_LOST "$bt" "$usb" "$version"
expected=fail
expect usb_handshake "$tmp/log" 4  # only the version is new

move='ble-eboard board move e2e4'
led='ble-eboard rx led on 123'
printf '%s\n' "$led" "$move" | expect reply_led
printf '%s\n' "$move" 'ble-eboard disconnected: timeout' "$led" | expect reply_led
expected=pass
printf '%s\n' "$led" "$move" "$led" | expect reply_led

# Mock systemctl in a child shell to exercise the EXIT trap.
bt_guard=$tmp/guard.conf
systemctl() {
    case "$*" in
        'show -p ActiveState '*) cat "$tmp/state" ;;
        'show -p DropInPaths '*) echo "$bt_guard" ;;
        'stop dgt-bt-board.service') echo inactive > "$tmp/state" ;;
        'start dgt-bt-board.service') echo active > "$tmp/state" ;;
        daemon-reload) return 0 ;;
        *) echo "Unexpected systemctl call: $*" >&2; return 1 ;;
    esac
}
cleanup() {
    begin_cleanup
    restore_bt
    return "$result"
}
scenario() (
    trap - EXIT
    save_bt_state
    # Simulate the Bluetooth phase starting the emulator through Wants=.
    echo active > "$tmp/state"
    case "$1" in
        bt_only) exit 0 ;;
        bt_failure) exit 1 ;;
    esac
    isolate_bt
    case "$1" in
        failure) exit 1 ;;
        leak) echo active > "$tmp/state"; check_bt_stopped || exit 1 ;;
        normal) cleanup ;;
    esac
)
for initial in active inactive; do
    for mode in bt_only bt_failure normal failure leak; do
        echo "$initial" > "$tmp/state"
        case "$mode" in
            bt_only|normal) expected=pass ;;
            *) expected=fail ;;
        esac
        expect scenario "$mode" 2>"$tmp/errors" || { cat "$tmp/errors" >&2; exit 1; }
        if [ "$mode" = leak ]; then grep -q 'expected .* to be inactive' "$tmp/errors" || exit 1; fi
        [ ! -e "$bt_guard" ] && [ "$(cat "$tmp/state")" = "$initial" ] || exit 1
    done
done
echo "VM board checks passed"
