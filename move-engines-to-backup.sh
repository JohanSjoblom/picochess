#!/bin/bash
###############################################################################
# move-engines-to-backup.sh
# --------------------------
# Moves installed engine resources
# from the Picochess repository to the backup folder.
#
# Used when preparing for a fresh engine installation.
# Compatible with install-picochess.sh backup layout.
###############################################################################
# Run this script as a normal user (not as root).
# Use it to prepare for installing the latest engines:
#
# 1. Move your existing engines to the backup folder:
#      > ./move-engines-to-backup.sh
#
# 2. Then run the main installer to re-install the latest engines:
#      > ./install-picochess.sh
###############################################################################


ARCH=$(uname -m)
REPO_DIR=${REPO_DIR:-/opt/picochess}
SRC_DIR="$REPO_DIR/engines"

if [ ! -d "$REPO_DIR" ]; then
    echo "Repository directory $REPO_DIR not found. Aborting." >&2
    exit 1
fi

INSTALL_USER="${SUDO_USER:-${USER:-}}"
if [ -z "$INSTALL_USER" ] || [ "$INSTALL_USER" = "root" ]; then
    INSTALL_USER=$(logname 2>/dev/null || true)
fi
if [ -z "$INSTALL_USER" ] || [ "$INSTALL_USER" = "root" ]; then
    INSTALL_USER=$(id -un 2>/dev/null || true)
fi
if [ -z "$INSTALL_USER" ] || [ "$INSTALL_USER" = "root" ]; then
    if getent passwd pi >/dev/null 2>&1; then
        INSTALL_USER="pi"
        echo "Warning: using fallback install user 'pi'." >&2
    else
        echo "Error: could not determine non-root install user. Set INSTALL_USER and retry." >&2
        exit 1
    fi
fi
INSTALL_USER_HOME=${HOME:-$(getent passwd "$INSTALL_USER" | cut -d: -f6)}
if [ -z "$INSTALL_USER_HOME" ]; then
    echo "Error: could not determine home directory for $INSTALL_USER." >&2
    exit 1
fi
BACKUP_DIR_BASE="$INSTALL_USER_HOME/pico_backups"
BACKUP_DIR="$BACKUP_DIR_BASE/current"
ENGINES_BACKUP_DIR="$BACKUP_DIR/engines_backup"

echo "---------------------------------------------"
echo " Moving PicoChess engine files to backup ..."
echo " Architecture: $ARCH"
echo " Source: $SRC_DIR"
echo " Backup: $ENGINES_BACKUP_DIR"
echo "---------------------------------------------"

# Build a fresh snapshot so a small install cannot inherit optional resources
# from a previous large backup. Publish it only after every move succeeds.
mkdir -p "$BACKUP_DIR" || exit 1
stage=$(mktemp -d "$BACKUP_DIR/engines_backup.XXXXXXXX") || exit 1
resources="$ARCH mame_emulation rodent3 rodent4 lc0_weights script_engines pgn_engine/pgn_audio"
previous=

rollback() {
    # Never overwrite a live directory or discard data if rollback itself fails.
    for name in $resources; do
        if [ -e "$stage/$name" ] || [ -L "$stage/$name" ]; then
            if [ -e "$SRC_DIR/$name" ] || [ -L "$SRC_DIR/$name" ] ||
                ! mv -T "$stage/$name" "$SRC_DIR/$name"; then
                echo "Error: could not roll back $name. Check $stage/$name" >&2
            fi
        fi
    done
    if [ -n "$previous" ] && [ -d "$previous" ] && [ ! -e "$ENGINES_BACKUP_DIR" ]; then
        mv -T "$previous" "$ENGINES_BACKUP_DIR" ||
            echo "Error: previous backup remains at $previous" >&2
    fi
    rmdir "$stage/pgn_engine" "$stage" 2>/dev/null || true
}

trap rollback EXIT
trap 'exit 1' HUP INT TERM
moved=false
for name in $resources; do
    [ -d "$SRC_DIR/$name" ] || continue
    if [ "$name" = pgn_engine/pgn_audio ]; then
        mkdir "$stage/pgn_engine" || exit 1
    fi
    echo "Moving $SRC_DIR/$name to backup ..."
    mv -T "$SRC_DIR/$name" "$stage/$name" || exit 1
    moved=true
done
if [ "$moved" = false ]; then
    echo "No engine resources to back up."
    exit 0
fi

if [ -d "$ENGINES_BACKUP_DIR" ]; then
    previous="$stage.previous"
    mv -T "$ENGINES_BACKUP_DIR" "$previous" || exit 1
    echo "Previous backup retained at $previous"
fi
mv -T "$stage" "$ENGINES_BACKUP_DIR" || exit 1
trap - EXIT HUP INT TERM
echo "Engine directories moved successfully to $ENGINES_BACKUP_DIR"
