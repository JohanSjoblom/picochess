# Emulated DGT boards (proof of concept)

These tools let you run PicoChess's unmodified DGT code (`dgt/board.py`) against
an emulated DGT e-board instead of a physical one. They were used for the test
results in [issue #573](https://github.com/JohanSjoblom/picochess/issues/573).

| File | What it does |
|---|---|
| `dgt_bt_board.py` | Bluetooth board. Takes over one of two linked BlueZ `btvirt` controllers through Google Bumble, shows up as `DGT_BT_12345`, accepts pairing, offers SPP on RFCOMM channel 1 and answers version, board dump, serial number, battery and clock acks. |
| `dgt_usb_board.py` | USB board. A CDC-ACM gadget on `dummy_hcd`, so the kernel sees a real `/dev/ttyACM*`. `unplug` and `plug` simulate the cable. |
| `harness.py` | Runs the real `DgtBoard` against a port, the PicoChess autoscan, or a built-in pty emulator. Prints `HARNESS OK` once the board version and start position arrive. |
| `vm_setup.sh` | Installs BlueZ tools, loads `hci_vhci`, creates the venv `/opt/dgt-bt-poc/venv` with Bumble. |
| `vm_run.sh` | BT path with the harness in temporary systemd units: fresh start, stop/start, SIGKILL. |
| `vm_service_setup.sh` | Boot-time units for `btvirt` and the BT board, ordered before `picochess.service`. |
| `vm_service_test.sh` | Scenarios against an installed `picochess.service`. |

## Requirements

A Linux x86_64 VM with root access. Tested on Debian 13 (amd64, generic
kernel). The kernel needs `hci_vhci` for Bluetooth and `dummy_hcd` plus
`libcomposite` for USB.

Containers do not work: the kernel refuses Bluetooth sockets outside the
initial network namespace, and the USB gadget needs kernel modules.

## Quick check without Bluetooth or USB

The protocol part runs anywhere PicoChess's Python dependencies are installed:

```bash
python dgt_bt_board.py --self-test
python harness.py --pty-emulator --exit-after-connect
```

## Bluetooth board with the harness

Run as the normal (non-root) test user from this directory, inside a checkout
of the repository (`harness.py` imports `dgt/` from it):

```bash
sudo sh vm_setup.sh
sudo sh vm_run.sh
```

`vm_setup.sh` adds the user to the `bluetooth` group; log in again before
`vm_run.sh`.

`vm_run.sh` starts its own `btvirt` and expects exactly two controllers. If
`vm_service_setup.sh` has already run, stop the boot-time units first and start
them again afterwards:

```bash
sudo systemctl stop picochess dgt-bt-board dgt-btvirt
sudo sh vm_run.sh
sudo systemctl start dgt-btvirt dgt-bt-board picochess
```

## Against an installed PicoChess

1. Install PicoChess with `sudo ./install-picochess.sh`, so that it lives in
   `/opt/picochess` and runs as `picochess.service`.
2. From this directory (any copy of it works; the scripts find their own files):

```bash
sudo sh vm_setup.sh
sudo sh vm_service_setup.sh
sudo sh vm_service_test.sh all
```

`vm_service_test.sh` takes `bt`, `usb` or `all` (default `bt`). It edits
`board-type` in `picochess.ini` and restarts the service.

- **A–D (Bluetooth):** `dgt` start, `dgt` → `noeboard`, `noeboard` → `dgt`,
  quick restarts with the last one during the BT handshake. Each step checks the
  board connection or its absence, the web server, and leftover `rfcomm`
  processes or devices.
- **U1–U3 (USB):** the BT board is stopped so it cannot take over. Then: connect,
  cable pulled and plugged back while PicoChess runs, and a service restart.

The script ends with `summary: N failure(s)`, exits nonzero if any check
failed and starts the BT board again. It keeps the logs of each step in
`/opt/picochess/logs/vm_service_test/<run>/<step>/`.

To run the USB board by hand:

```bash
sudo /opt/dgt-bt-poc/venv/bin/python dgt_usb_board.py
sudo /opt/dgt-bt-poc/venv/bin/python dgt_usb_board.py unplug
sudo /opt/dgt-bt-poc/venv/bin/python dgt_usb_board.py plug
```

## Cleanup

```bash
sudo systemctl disable --now dgt-bt-board.service dgt-btvirt.service
sudo rm /etc/systemd/system/dgt-bt-board.service /etc/systemd/system/dgt-btvirt.service
sudo rm -r /etc/systemd/system/picochess.service.d/dgt-bt-poc.conf /etc/modules-load.d/dgt-bt-poc.conf /opt/dgt-bt-poc
sudo systemctl daemon-reload
```

## Not covered

- DGT Pi: `hciuart`, the I²C clock (`dgtpicom`), and the `rfcomm release`
  branch that only runs on non-x86_64.
- Real radio and real boards. A virtual controller does not reproduce firmware
  quirks of real Bluetooth modules.
- BLE boards from other makers (Chessnut, ChessLink and others).
- Windows and macOS.
