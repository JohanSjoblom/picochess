#!/bin/sh
#
# Installation script for a DGTPi or another GPIO-wired DGT3000 clock
# Normally invoked by install-picochess.sh dgtpi
#
# you also need to set dgtpi = True in ini file - use with care, know what you are doing
# you can use the example ini file picochess.ini.example-dgtpi-clock
REPO_DIR="/opt/picochess"

if [ ! -d "$REPO_DIR" ]; then
    echo "Error: $REPO_DIR not found. Run install-picochess.sh first." >&2
    exit 1
fi

echo "setting up dgtpi service for hardwired clock like DGTPi"
cd "$REPO_DIR" || exit 1
if [ ! -f "etc/$(uname -m)/dgtpicom" ] || [ ! -f "etc/$(uname -m)/dgtpicom.so" ]; then
    echo "Error: no DGTPi clock driver for $(uname -m) in $REPO_DIR/etc" >&2
    exit 1
fi
if [ ! -f "$REPO_DIR/picochess.ini" ]; then
    if [ -f "$REPO_DIR/picochess.ini.example-dgtpi-clock" ]; then
        cp "$REPO_DIR/picochess.ini.example-dgtpi-clock" "$REPO_DIR/picochess.ini"
        if [ -n "$SUDO_USER" ]; then
            chown "$SUDO_USER:$SUDO_USER" "$REPO_DIR/picochess.ini"
        fi
        echo "Created picochess.ini from picochess.ini.example-dgtpi-clock"
    else
        echo "Warning: picochess.ini.example-dgtpi-clock not found; picochess.ini not created" >&2
    fi
fi
ln -sf "$REPO_DIR/etc/$(uname -m)/dgtpicom" "$REPO_DIR/etc/dgtpicom"
ln -sf "$REPO_DIR/etc/$(uname -m)/dgtpicom.so" "$REPO_DIR/etc/dgtpicom.so"

# The clock needs /dev/mem. Root runs only root-owned copies: the install user
# owns /opt/picochess and could otherwise replace what runs with those rights.
HELPER_DIR="/usr/local/libexec/picochess"
CLOCK_GROUP=$(id -gn "${INSTALL_USER:-${SUDO_USER:-pi}}" 2>/dev/null || echo pi)
install -d -o root -g root -m 0755 "$HELPER_DIR" || exit 1
install -o root -g root -m 0755 "etc/$(uname -m)/dgtpicom" "$HELPER_DIR/dgtpicom" || exit 1
install -o root -g root -m 0644 "etc/$(uname -m)/dgtpicom.so" "$HELPER_DIR/dgtpicom.so" || exit 1
install -o root -g root -m 0644 dgt/pi_clock_service.py "$HELPER_DIR/dgtpi-clock-service.py" || exit 1

# PicoChess loses its own clock rights during installation, so a clock
# service that is not installed and listening must fail the installation.
cp etc/dgtpi.service /etc/systemd/system/ || exit 1
cp etc/picochess-dgtpi.service /etc/systemd/system/ || exit 1
sed "s|^SocketGroup=.*|SocketGroup=$CLOCK_GROUP|" etc/picochess-dgtpi.socket \
    > /etc/systemd/system/picochess-dgtpi.socket || exit 1
# Standby is optional and may be customized: only move an installed unit's
# ExecStart to the root-owned dgtpicom and keep the rest of it.
STANDBY_UNIT=/etc/systemd/system/dgtpistandby.service
if grep -q "^ExecStart=.*$REPO_DIR/etc/dgtpicom" "$STANDBY_UNIT" 2>/dev/null; then
    STANDBY=$(sed "/^ExecStart=/s|$REPO_DIR/etc/dgtpicom|$HELPER_DIR/dgtpicom|g" "$STANDBY_UNIT") || exit 1
    printf '%s\n' "$STANDBY" > "$STANDBY_UNIT" || exit 1
fi
cp etc/unblock-bt.service /etc/systemd/system/
systemctl daemon-reload || exit 1
systemctl enable dgtpi.service
systemctl enable unblock-bt.service
systemctl enable picochess-dgtpi.socket || exit 1
# Pick up a changed socket group and the new service code after an update;
# the socket starts the service again on the next connection.
systemctl stop picochess-dgtpi.service
systemctl restart picochess-dgtpi.socket || exit 1

echo "PicoChess reaches the clock through picochess-dgtpi.service; it needs no clock rights itself"

echo " ------- "
echo "DGTPi clock installation complete. Please reboot"
echo "If picochess.ini was missing, it was created from picochess.ini.example-dgtpi-clock"
echo "Otherwise, update picochess.ini with dgt clock setting dgtpi = True"
echo "If picochess.ini already existed, this script does not change it"
echo "NOTE: dgtpi = True setting should be used with care, only for DGTPi clocks"
echo "In case of problems have a look in the log $REPO_DIR/logs/picochess.log"
