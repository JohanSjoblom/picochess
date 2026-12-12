#!/bin/sh
#
# Build bluepy-helper from the pinned bluepy source into a root-owned file and
# give that copy the Bluetooth rights. Normally invoked by install-picochess.sh.
#
# The helper pip builds lives in the venv, which the install user owns, so its
# capabilities are not given to that copy. The Bluetooth drivers use
# /usr/local/libexec/picochess/bluepy-helper when it exists.

BLUEPY_VERSION="1.3.0"
BLUEPY_SHA256="2a71edafe103565fb990256ff3624c1653036a837dfc90e1e32b839f83971cec"
BLUEPY_URL="https://files.pythonhosted.org/packages/source/b/bluepy/bluepy-$BLUEPY_VERSION.tar.gz"
HELPER_DIR="${BLUEPY_HELPER_DIR:-/usr/local/libexec/picochess}"
HELPER="$HELPER_DIR/bluepy-helper"
STAMP="$HELPER.sha256"
INSTALL_GROUP=$(id -gn "${INSTALL_USER:-${SUDO_USER:-pi}}" 2>/dev/null || echo pi)
STAGED="$HELPER.new"

# Give a copy of $1 its group, mode and rights as $STAGED, then rename it over
# the helper, so a failure leaves any installed helper as it was.
install_staged() {
    if ! install -o root -g "$INSTALL_GROUP" -m 0750 "$1" "$STAGED" || \
            ! setcap 'cap_net_raw,cap_net_admin+eip' "$STAGED"; then
        rm -f "$STAGED"
        echo "Error: could not install bluepy-helper" >&2
        exit 1
    fi
    mv -f "$STAGED" "$HELPER" || { rm -f "$STAGED"; exit 1; }
}

if [ -x "$HELPER" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$BLUEPY_SHA256" ]; then
    CAPS=$(getcap "$HELPER" 2>/dev/null)
    if [ -n "$(find "$HELPER" -prune -group "$INSTALL_GROUP" 2>/dev/null)" ] && \
            echo "$CAPS" | grep -q 'cap_net_raw' && echo "$CAPS" | grep -q 'cap_net_admin' && \
            echo "$CAPS" | grep -q '[=+]eip'; then
        echo "bluepy-helper $BLUEPY_VERSION already installed at $HELPER"
        exit 0
    fi
    # The install user or the rights changed: repair a copy, not the live helper.
    install_staged "$HELPER"
    echo "Updated the group and rights of bluepy-helper at $HELPER"
    exit 0
fi

BUILD_DIR=$(mktemp -d) || exit 1
trap 'rm -rf "$BUILD_DIR"' EXIT
ARCHIVE="$BUILD_DIR/bluepy-$BLUEPY_VERSION.tar.gz"
SOURCE="$BUILD_DIR/bluepy-$BLUEPY_VERSION/bluepy"

echo "Building bluepy-helper $BLUEPY_VERSION from source"
wget -q -O "$ARCHIVE" "$BLUEPY_URL" || { echo "Error: could not download $BLUEPY_URL" >&2; exit 1; }
ACTUAL=$(sha256sum "$ARCHIVE" | cut -d' ' -f1)
if [ "$ACTUAL" != "$BLUEPY_SHA256" ]; then
    echo "Error: SHA-256 mismatch for bluepy-$BLUEPY_VERSION.tar.gz: $ACTUAL" >&2
    exit 1
fi
tar -xzf "$ARCHIVE" -C "$BUILD_DIR" || exit 1
make -C "$SOURCE" bluepy-helper >/dev/null || { echo "Error: bluepy-helper build failed" >&2; exit 1; }

install -d -o root -g root -m 0755 "$HELPER_DIR" || exit 1
install_staged "$SOURCE/bluepy-helper"
printf '%s\n' "$BLUEPY_SHA256" > "$STAMP"
echo "Installed bluepy-helper at $HELPER"
