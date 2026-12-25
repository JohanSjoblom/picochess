# Shared by the USB and BLE VM tests. Run each test as the only user of the emulators.
bt_unit=dgt-bt-board.service
bt_isolated=0
bt_guard=/run/systemd/system/$bt_unit.d/90-picochess-test.conf

check_bt_stopped() {
    # A failed systemctl query must also fail the test.
    state=$(systemctl show -p ActiveState --value "$bt_unit") || return 1
    if [ ! -f "$bt_guard" ] || [ "$state" != inactive ]; then
        echo "FAIL: expected $bt_unit to be inactive with $bt_guard installed" >&2
        return 1
    fi
}

restore_bt() {
    rm -f "$bt_guard" && systemctl daemon-reload || exit 1
    if [ "$bt_state" = active ]; then
        systemctl start "$bt_unit" || exit 1
    fi
    bt_isolated=0
    trap - HUP INT TERM
}

save_bt_state() {
    bt_state=$(systemctl show -p ActiveState --value "$bt_unit") || exit 1
    case "$bt_state" in
        active) ;;
        inactive)
            # PicoChess can start the emulator through Wants= before USB isolation.
            # Cover early exits until isolate_bt installs its own cleanup trap.
            trap 'systemctl stop "$bt_unit" || exit 1' EXIT
            trap 'exit 1' HUP INT TERM
            ;;
        *) echo "Unexpected $bt_unit state: $bt_state" >&2; exit 1 ;;
    esac
}

isolate_bt() {
    # The unit in /etc takes precedence over a runtime mask. A runtime drop-in
    # applies to that unit and skips every start while the file itself exists.
    mkdir -p "${bt_guard%/*}" || exit 1
    (set -C; printf '[Unit]\nConditionPathExists=!%s\n' "$bt_guard" > "$bt_guard") || exit 1
    trap 'cleanup || exit 1' EXIT
    trap 'exit 1' HUP INT TERM
    systemctl daemon-reload || exit 1
    systemctl show -p DropInPaths --value "$bt_unit" | grep -Fqw "$bt_guard" || {
        echo "FAIL: systemd did not load $bt_guard" >&2
        exit 1
    }
    systemctl stop "$bt_unit" || exit 1
    bt_isolated=1
    check_bt_stopped || exit 1
}

begin_cleanup() {
    trap - EXIT
    trap '' HUP INT TERM
    result=0
    if ! check_bt_stopped; then
        result=1
        systemctl stop "$bt_unit" || echo "Failed to stop $bt_unit" >&2
    fi
}

usb_handshake() {  # log file, line count before replug
    awk -v mark="$2" '
        NR <= mark { next }
        /board connected to / { usb = /board connected to \/dev\/ttyACM[0-9]+([[:space:]]|$)/ }
        /EVT_BOARD_CONNECTION_LOST|treating the link as lost/ { usb = 0 }
        usb && /board version/ { ok = 1 }
        END { exit !ok }
    ' "$1"
}

reply_led() {  # journal of one emulator invocation on stdin
    awk '
        /board move / { moved = /board move e2e4$/ }
        /(dis)?connected:/ { moved = 0 }
        moved && /rx led on / { ok = 1 }
        END { exit !ok }
    '
}
