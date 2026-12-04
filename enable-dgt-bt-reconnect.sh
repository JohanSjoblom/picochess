#!/bin/sh
set -eu

USER_NAME="${SUDO_USER:-$(id -un)}"
SUDOERS_FILE="/etc/sudoers.d/picochess-dgt-bt-reconnect"
SOURCE_PATH="/opt/picochess/reconnect-dgt-bt.sh"
# sudo must only run a root-owned copy: the install user owns /opt/picochess
# and could otherwise rewrite the script and run anything as root.
HELPER_DIR="/usr/local/libexec/picochess"
SCRIPT_PATH="${HELPER_DIR}/reconnect-dgt-bt.sh"

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run with sudo: sudo ./enable-dgt-bt-reconnect.sh"
    exit 1
fi

if [ ! -f "${SOURCE_PATH}" ]; then
    echo "reconnect-dgt-bt.sh not found at ${SOURCE_PATH}"
    exit 1
fi

install -d -o root -g root -m 0755 "${HELPER_DIR}"
install -o root -g root -m 0755 "${SOURCE_PATH}" "${SCRIPT_PATH}"

echo "${USER_NAME} ALL=NOPASSWD: ${SCRIPT_PATH}" > "${SUDOERS_FILE}"
chmod 0440 "${SUDOERS_FILE}"

if visudo -cf "${SUDOERS_FILE}" >/dev/null 2>&1; then
    echo "DGT BT reconnect enabled for user ${USER_NAME}"
    exit 0
fi

echo "sudoers validation failed, removing ${SUDOERS_FILE}"
rm -f "${SUDOERS_FILE}"
exit 1
