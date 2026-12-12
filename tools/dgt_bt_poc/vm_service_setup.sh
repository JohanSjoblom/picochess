#!/bin/sh
# Install the virtual controllers and the emulated DGT_BT board as boot-time services,
# so an installed picochess.service finds the board after restarts and reboots.
# Run as the test user after vm_setup.sh and install-picochess.sh: sudo sh vm_service_setup.sh
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
VENV=${VENV:-/opt/dgt-bt-poc/venv}

cat > /etc/systemd/system/dgt-btvirt.service <<EOF
[Unit]
Description=PoC: two linked virtual Bluetooth controllers (btvirt)
Before=bluetooth.service picochess.service

[Service]
ExecStartPre=/sbin/modprobe hci_vhci
ExecStart=/usr/bin/btvirt -l2

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/dgt-bt-board.service <<EOF
[Unit]
Description=PoC: emulated DGT_BT board on hci1 (Bumble)
Requires=dgt-btvirt.service
After=dgt-btvirt.service bluetooth.service
Before=picochess.service

[Service]
# Wait for btvirt's second controller; dgt_bt_board.py brings it down before taking it over.
ExecStartPre=/bin/sh -c 'for i in \$\$(seq 40); do [ -e /sys/class/bluetooth/hci1 ] && break; sleep 0.5; done; sleep 2'
ExecStart=$VENV/bin/python $DIR/dgt_bt_board.py --hci 1
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

mkdir -p /etc/systemd/system/picochess.service.d
cat > /etc/systemd/system/picochess.service.d/dgt-bt-poc.conf <<EOF
[Unit]
Wants=dgt-bt-board.service
After=dgt-bt-board.service
EOF

systemctl daemon-reload
systemctl enable --now dgt-btvirt.service dgt-bt-board.service
sleep 3
systemctl is-active dgt-btvirt.service dgt-bt-board.service
