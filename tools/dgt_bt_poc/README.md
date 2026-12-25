# Emulated e-boards (proof of concept)

These tools let you run PicoChess's unmodified DGT code (`dgt/board.py`) against
an emulated DGT e-board instead of a physical one. They were used for the test
results in [issue #573](https://github.com/JohanSjoblom/picochess/issues/573).
`ble_eboard.py` does the same for the Bluetooth LE drivers of ChessLink,
Chessnut and iChessOne.

| File | What it does |
|---|---|
| `dgt_bt_board.py` | Bluetooth board. Takes over one of two linked BlueZ `btvirt` controllers through Google Bumble, shows up as `DGT_BT_12345`, accepts pairing, offers SPP on RFCOMM channel 1 and answers version, board dump, serial number, battery and clock acks. |
| `dgt_usb_board.py` | USB board. A CDC-ACM gadget on `dummy_hcd`, so the kernel sees a real `/dev/ttyACM*`. `unplug` and `plug` simulate the cable. |
| `harness.py` | Runs the real `DgtBoard` against a port, the PicoChess autoscan, or a built-in pty emulator. Prints `HARNESS OK` once the board version and start position arrive. |
| `vm_setup.sh` | Installs BlueZ tools, loads `hci_vhci`, creates the venv `/opt/dgt-bt-poc/venv` with Bumble. |
| `vm_run.sh` | BT path with the harness in temporary systemd units: fresh start, stop/start, SIGKILL. |
| `vm_service_setup.sh` | Boot-time units for `btvirt` and the BT board, ordered before `picochess.service`. |
| `vm_service_test.sh` | Scenarios against an installed `picochess.service`. |
| `ble_eboard.py` | Bluetooth LE boards: ChessLink (Millennium), Chessnut and iChessOne. Takes over the second `btvirt` controller, advertises the board's name with its GATT service, answers the driver's commands and plays moves given on the command line. |
| `vm_ble_test.sh` | The three BLE boards against an installed `picochess.service`. |
| `lima_arm64.sh` | On a Mac with Apple Silicon: creates a Debian 13 arm64 VM with Lima, with a kernel that has `hci_vhci`. |

## Requirements

A Linux VM with root access. Tested on Debian 13 amd64 (generic kernel) and
Debian 13 arm64 (a Lima VM on Apple Silicon, see below). The kernel needs
`hci_vhci` for Bluetooth and `dummy_hcd` plus `libcomposite` for USB.
`vm_setup.sh` adds the test user to `bluetooth` and `dialout`, as Raspberry Pi
OS does for its first user.

### arm64 VM on Apple Silicon

[Lima](https://lima-vm.io) runs Debian 13 arm64 natively with Apple's
virtualization, the same architecture as a Raspberry Pi. From this directory
on the Mac:

```bash
brew install lima
sh lima_arm64.sh            # creates the VM pico-arm64
limactl shell pico-arm64
```

`lima_arm64.sh` makes two kernel changes that `vm_setup.sh` relies on. Lima's
Debian image boots the `cloud-arm64` kernel, which has no Bluetooth at all, so
the script switches to Debian's generic arm64 kernel. That kernel is built
without `hci_vhci` (`CONFIG_BT_HCIVHCI` is not set), so the script builds the
module from the kernel's own source. After a kernel update, run the build part
again or recreate the VM. The USB gadget modules are part of the arm64 kernel.

Inside the VM, continue with [Testing a branch](#testing-a-branch). Stop the
VM with `limactl stop pico-arm64` and remove it with `limactl delete pico-arm64`.

Containers do not work: the kernel refuses Bluetooth sockets outside the
initial network namespace, and the USB gadget needs kernel modules.

## Quick check without Bluetooth or USB

The protocol part runs anywhere PicoChess's Python dependencies are installed:

```bash
python dgt_bt_board.py --self-test
python ble_eboard.py --self-test
sh test_vm_board_checks.sh
python harness.py --pty-emulator --exit-after-connect
```

## Bluetooth board with the harness

Run as the normal (non-root) test user from this directory, inside a checkout
of the repository (`harness.py` imports `dgt/` from it):

```bash
sudo sh vm_setup.sh
sudo sh vm_run.sh
```

`vm_setup.sh` adds the user to the `bluetooth` and `dialout` groups; log in again before
`vm_run.sh`.

`vm_run.sh` starts its own `btvirt` and expects exactly two controllers. If
`vm_service_setup.sh` has already run, stop the boot-time units first and start
them again afterwards:

```bash
sudo systemctl stop picochess dgt-bt-board dgt-btvirt
sudo sh vm_run.sh
sudo systemctl start dgt-btvirt dgt-bt-board picochess
```

## Testing a branch

To test a pull request or another branch, put its code in `/opt/picochess`
before the installer runs. `install-picochess.sh` updates `master` and
named branches from GitHub, but leaves a detached checkout as it is:

```bash
sudo install -d -o "$USER" -g "$USER" /opt/picochess
git clone https://github.com/JohanSjoblom/picochess /opt/picochess
cd /opt/picochess
git fetch https://github.com/<owner>/picochess <branch>
git checkout --detach FETCH_HEAD
sudo ./install-picochess.sh
sudo systemctl start picochess   # a first installation expects a reboot
```

On an existing installation, run the same `git fetch` and `git checkout` in
`/opt/picochess`, then `sudo ./install-picochess.sh pico` to repeat the update
steps without a system upgrade. Back up `picochess.ini` first if the test
changes it.

The tools in this directory need not come from the branch under test; any
checkout of the branch that has them works. Then follow the next section.

## Against an installed PicoChess

1. Install PicoChess with `sudo ./install-picochess.sh` (or as described in
   [Testing a branch](#testing-a-branch)), so that it lives in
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
  U2 requires a new `/dev/ttyACM*` connection and a version on that same
  connection after replugging.

The script ends with `summary: N failure(s)`, exits nonzero if any check
failed and restores the previous BT board state. It keeps the logs of each step in
`/opt/picochess/logs/vm_service_test/<run>/<step>/`.

To run the USB board by hand:

```bash
sudo /opt/dgt-bt-poc/venv/bin/python dgt_usb_board.py
sudo /opt/dgt-bt-poc/venv/bin/python dgt_usb_board.py unplug
sudo /opt/dgt-bt-poc/venv/bin/python dgt_usb_board.py plug
```

## Bluetooth LE boards

ChessLink uses its own bluepy transport (`eboard/chesslink/chess_link_bluepy.py`);
Chessnut and iChessOne share `eboard/ble_transport.py`. All three run
`bluepy-helper`, which needs `cap_net_raw` and `cap_net_admin` for scanning.
After `vm_service_setup.sh`:

```bash
sudo sh vm_ble_test.sh all
```

`vm_ble_test.sh` takes `chesslink`, `chessnut`, `ichessone` or `all` (default).
For each board, step `L<n>` checks that PicoChess connects over BLE, that
`e2e4` made on the board arrives as the user's move, and that the LEDs for the
engine's reply light up after the move in the same emulator session. It prints
which `bluepy-helper` ran and as which user. Afterwards it restores `board-type` and the DGT_BT board and checks
that PicoChess connects to it again. Logs per step, including the board's, are kept in
`/opt/picochess/logs/vm_ble_test/<run>/<step>/`.

The test works around three properties of the virtual setup:

- **No scanning.** With `btvirt`, bluepy 1.3.0 finds the board but raises
  `Device disconnected` when it stops the scan, also as root. The script writes
  the board's address to the driver's config file (`chess_link_config.json`,
  `chessnut_config.json` or `ichessone_config.json`), so the driver connects
  without a scan.
- **Shared address.** The BLE boards take over `hci1`, the controller of the
  DGT_BT board, and so its address. Links to that address can outlive the board
  process, and once the DGT_BT board is paired, `bluetoothd` connects to the
  address by itself and holds the only LE link. Before each board the script
  drops the links, restarts `bluetoothd` and removes its record of the address.
  It does the same at the end; PicoChess then pairs the DGT_BT board again.
- **One controller.** `picochess.service` starts the DGT_BT board through
  `Wants=`. Both USB and BLE tests install a temporary systemd drop-in that
  blocks starts while the test runs. They check the board is inactive after
  each PicoChess restart and remove the drop-in on exit or interruption.
  Run one VM test at a time.

To run one board by hand, stop the DGT_BT board first (see above), then:

```bash
sudo /opt/dgt-bt-poc/venv/bin/python ble_eboard.py --board chessnut --hci 1 --moves e2e4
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
- BLE board discovery by scanning (see above) and the Chessnut Move,
  whose protocol differs from the regular Chessnut.
- Windows and macOS.
