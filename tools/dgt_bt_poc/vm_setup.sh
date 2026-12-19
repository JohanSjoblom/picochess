#!/bin/sh
# One-time setup of a Debian 13 VM for the DGT Bluetooth proof of concept.
# Run as the test user: sudo sh vm_setup.sh
set -eu
: "${SUDO_USER:?run with sudo as the test user}"
VENV=/opt/dgt-bt-poc/venv

apt-get update
apt-get install -y bluez bluez-test-tools python3-venv
modprobe hci_vhci
echo hci_vhci > /etc/modules-load.d/dgt-bt-poc.conf

missing=0
for tool in btvirt btmgmt bluetoothctl rfcomm; do
    command -v "$tool" >/dev/null || { echo "MISSING: $tool"; missing=1; }
done

python3 -m venv "$VENV"
"$VENV/bin/pip" install -q bumble pyserial==3.5 configobj==5.0.9 chess==1.11.2 typing_extensions
# PicoChess talks to bluetoothd through bluetoothctl and opens /dev/rfcomm* and /dev/ttyACM*,
# which belong to dialout. Pi OS gives its first user both groups; plain Debian may not.
usermod -aG bluetooth,dialout "$SUDO_USER"

"$VENV/bin/python" -c "import bumble, serial, chess, configobj; print('python deps ok')"
[ "$missing" -eq 0 ] && echo "setup ok" || { echo "setup incomplete"; exit 1; }
