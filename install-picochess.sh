#!/bin/sh
#
# Installation script for picochess
# Run this script as root (sudo)
#

usage() {
    cat <<EOF
Usage: $0 [pico] [small|large] [noengines] [dgtpi|dgt3000] [kiosk] [pi3] [master] [reset]

Run with sudo. Engine packages:
  small   Minimum engine package for a fresh installation (default); keeps existing engines.
  large   Larger engine package, including MAME, Rodent engines and PGN audio.
          Backs up and reinstalls engine resources when engines are already present.

Package choice controls contents and download size, independently of headless or desktop use.
"lite" is a deprecated alias for "large". DGTPi clock support and kiosk setup are separate options.

Other options:
  pico        Skip system update (must be first).
  noengines   Skip engine installation.
  dgtpi       Install DGTPi GPIO clock support.
  dgt3000     Use a standalone DGT3000 through a DGT eboard.
  kiosk       Enable autologin and kiosk autostart.
  pi3         Install Raspberry Pi 3 Bluetooth unblock service.
  master      Switch checkout to origin/master.
  reset       Back up and replace kiosk.sh and picochess.ini with defaults.

Examples:
  sudo ./install-picochess.sh small
  sudo ./install-picochess.sh large
  sudo ./install-picochess.sh large dgtpi
EOF
}

for arg in "$@"; do
    case "$arg" in
        -h|--help|help) usage; exit 0 ;;
    esac
done

# REPO_DIR must be set early and remember that the Python code has hardcoded /opt/picochess paths
# See install-picochess.md documentation for more info
REPO_DIR="/opt/picochess"
BRANCH="master"
INSTALL_USER="${SUDO_USER:-${USER:-}}"
if [ -z "$INSTALL_USER" ] || [ "$INSTALL_USER" = "root" ]; then
    INSTALL_USER=$(logname 2>/dev/null || true)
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
if [ "$INSTALL_USER" != "pi" ]; then
    echo "Info: install user is '$INSTALL_USER' (not 'pi')."
fi
INSTALL_USER_HOME=$(getent passwd "$INSTALL_USER" | cut -d: -f6)
if [ -z "$INSTALL_USER_HOME" ]; then
    echo "Error: could not determine home directory for $INSTALL_USER." >&2
    exit 1
fi
BACKUP_DIR_BASE="$INSTALL_USER_HOME/pico_backups"
BACKUP_DIR="$BACKUP_DIR_BASE/current"
WORKING_COPY_DIR="$BACKUP_DIR/working_copy"
UNTRACKED_DIR="$BACKUP_DIR/untracked_files"

# Parameters:
#   pico       -> skip system update
#   small/large -> choose engine pack (default: small; lite is a deprecated alias)
#   noengines  -> skip engine installation
#   dgt3000    -> select a standalone DGT3000 connected through a DGT eboard
#   DGT3000    -> select a standalone DGT3000 connected through a DGT eboard
#   dgtpi      -> install DGTPi clock support
#   kiosk      -> enable autologin and kiosk autostart
#   pi3        -> install Bluetooth unblock service for Raspberry Pi 3
#   master     -> switch checkout back to origin/master before installing
#   reset      -> back up and reset kiosk.sh and picochess.ini to current defaults
SKIP_UPDATE=false
ENGINE_VARIANT="small"
SKIP_ENGINES=false
INSTALL_DGTPI=false
INSTALL_DGT3000=false
EXPLICIT_ENGINE_VARIANT=false
INSTALL_KIOSK=false
INSTALL_PI3_BT=false
FORCE_MASTER=false
RESET_SETTINGS=false

# Handle optional "pico" flag (skip system update)
if [ "$1" = "pico" ]; then
    SKIP_UPDATE=true
    shift
fi

# Parse remaining args for engine variant / noengines
for arg in "$@"; do
    case "$arg" in
        small|large)
            ENGINE_VARIANT="$arg"
            EXPLICIT_ENGINE_VARIANT=true
            ;;
        lite)
            echo 'Warning: engine package "lite" is deprecated; use "large" instead.' >&2
            ENGINE_VARIANT="large"
            EXPLICIT_ENGINE_VARIANT=true
            ;;
        noengines)
            SKIP_ENGINES=true
            ;;
        dgt3000|DGT3000)
            INSTALL_DGT3000=true
            ;;
        dgtpi|DGTPi|DGTPI)
            INSTALL_DGTPI=true
            ;;
        kiosk|KIOSK)
            INSTALL_KIOSK=true
            ;;
        pi3|PI3)
            INSTALL_PI3_BT=true
            ;;
        master|MASTER)
            FORCE_MASTER=true
            ;;
        reset|RESET)
            RESET_SETTINGS=true
            ;;
    esac
done

if [ "$INSTALL_DGTPI" = true ] && [ "$INSTALL_DGT3000" = true ]; then
    echo "Error: choose either dgtpi or dgt3000, not both." >&2
    exit 2
fi

if [ "$RESET_SETTINGS" = true ]; then
    echo "WARNING: reset mode will replace local kiosk.sh and picochess.ini customizations."
    echo "Existing files will be retained as one .backup copy before replacement."
fi

set_ini_setting() {
    ini_file=$1
    ini_key=$2
    ini_value=$3
    tmp_file="${ini_file}.tmp.$$"

    if [ ! -f "$ini_file" ]; then
        return 0
    fi

    if grep -Eq "^[[:space:]]*${ini_key}[[:space:]]*=" "$ini_file"; then
        awk -v key="$ini_key" -v value="$ini_value" '
            $0 ~ "^[[:space:]]*" key "[[:space:]]*=" {
                print key " = " value
                next
            }
            { print }
        ' "$ini_file" > "$tmp_file" && mv "$tmp_file" "$ini_file"
    elif grep -Eq "^[[:space:]]*#[[:space:]]*${ini_key}[[:space:]]*=" "$ini_file"; then
        awk -v key="$ini_key" -v value="$ini_value" '
            !done && $0 ~ "^[[:space:]]*#[[:space:]]*" key "[[:space:]]*=" {
                print key " = " value
                done = 1
                next
            }
            { print }
        ' "$ini_file" > "$tmp_file" && mv "$tmp_file" "$ini_file"
    else
        printf "\n%s = %s\n" "$ini_key" "$ini_value" >> "$ini_file"
    fi
}

find_boot_config() {
    for boot_config in /boot/firmware/config.txt /boot/config.txt; do
        if [ -f "$boot_config" ]; then
            printf "%s\n" "$boot_config"
            return 0
        fi
    done
    return 1
}

is_unsigned_integer() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
        *) return 0 ;;
    esac
}

configure_dgtpi_clock_timing() {
    boot_config=$(find_boot_config 2>/dev/null || true)
    core_freq_value=${DGTPI_CORE_FREQ:-300}
    core_freq_min_value=${DGTPI_CORE_FREQ_MIN:-300}

    if ! is_unsigned_integer "$core_freq_value"; then
        echo "Warning: invalid DGTPI_CORE_FREQ='$core_freq_value'; using 300." >&2
        core_freq_value=300
    fi
    if ! is_unsigned_integer "$core_freq_min_value"; then
        echo "Warning: invalid DGTPI_CORE_FREQ_MIN='$core_freq_min_value'; using 300." >&2
        core_freq_min_value=300
    fi

    if [ -z "$boot_config" ]; then
        echo "Warning: no /boot/firmware/config.txt or /boot/config.txt found; skipping DGTPi clock timing." >&2
        return 0
    fi

    tmp_file="${boot_config}.picochess-tmp.$$"
    awk '
        $0 == "# BEGIN PicoChess DGTPi clock timing" { skip = 1; next }
        $0 == "# END PicoChess DGTPi clock timing" { skip = 0; next }
        skip { next }
        { print }
    ' "$boot_config" > "$tmp_file" || {
        echo "Warning: failed to prepare DGTPi clock timing update for $boot_config." >&2
        rm -f "$tmp_file"
        return 0
    }

    {
        printf "# BEGIN PicoChess DGTPi clock timing\n"
        printf "# Keep DGTPi GPIO clock communication stable on Raspberry Pi 3.\n"
        printf "[all]\n"
        printf "core_freq=%s\n" "$core_freq_value"
        printf "core_freq_min=%s\n" "$core_freq_min_value"
        printf "[all]\n"
        printf "# END PicoChess DGTPi clock timing\n"
    } >> "$tmp_file"

    if cmp -s "$boot_config" "$tmp_file"; then
        rm -f "$tmp_file"
        echo "DGTPi clock timing already configured in $boot_config."
        return 0
    fi

    backup_file="${boot_config}.picochess-backup.$(date +%Y%m%d%H%M%S)"
    if cp -p "$boot_config" "$backup_file" && mv "$tmp_file" "$boot_config"; then
        echo "Configured DGTPi clock timing in $boot_config."
        echo "Backup saved as $backup_file."
    else
        echo "Warning: failed to update $boot_config for DGTPi clock timing." >&2
        rm -f "$tmp_file"
    fi
}

remove_dgtpi_clock_timing() {
    boot_config=$(find_boot_config 2>/dev/null || true)

    if [ -z "$boot_config" ]; then
        echo "No boot config found; no legacy DGTPi clock timing to remove."
        return 0
    fi

    backup_file="${boot_config}.picochess-backup.$(date +%Y%m%d%H%M%S)"
    remove_managed_block \
        "$boot_config" \
        "# BEGIN PicoChess DGTPi clock timing" \
        "# END PicoChess DGTPi clock timing" \
        "$backup_file"
}

remove_dgtpi_clock_support() {
    dgtpi_service=/etc/systemd/system/dgtpi.service

    if systemctl is-enabled dgtpi.service >/dev/null 2>&1; then
        if ! systemctl disable dgtpi.service; then
            echo "Error: could not disable legacy dgtpi.service." >&2
            return 1
        fi
    fi

    if [ -e "$dgtpi_service" ] || [ -L "$dgtpi_service" ]; then
        if ! rm -f "$dgtpi_service"; then
            echo "Error: could not remove legacy $dgtpi_service." >&2
            return 1
        fi
        if ! systemctl daemon-reload; then
            echo "Error: could not reload systemd after removing dgtpi.service." >&2
            return 1
        fi
        echo "Removed legacy dgtpi.service for standalone DGT3000 mode."
    else
        echo "Legacy dgtpi.service is already absent."
    fi

    remove_dgtpi_clock_timing
}

# BEGIN engine selection (kept identical in both standalone installers)
select_engine_package() {
    COMPAT=false
    glibc=$(getconf GNU_LIBC_VERSION 2>/dev/null |
        awk '$1 == "glibc" && $2 ~ /^[0-9]+\.[0-9]+$/ {print $2}')
    case "$ARCH:$ENGINE_VARIANT" in
        aarch64:small) required_cxx=GLIBCXX_3.4.30 ;;
        *) required_cxx=GLIBCXX_3.4.32 ;;
    esac

    # ldconfig may be outside the install user's PATH. Ignore 32-bit entries.
    libstdcpp=$(PATH="$PATH:/usr/sbin:/sbin" LC_ALL=C ldconfig -p 2>/dev/null |
        awk '$1 == "libstdc++.so.6" && /libc6,(x86-64|AArch64)/ {print $NF; exit}')
    if [ -n "$glibc" ] && awk -v version="$glibc" 'BEGIN {
        split(version, v, "[.]")
        exit !(v[1] < 2 || (v[1] == 2 && v[2] < 38))
    }'; then
        COMPAT=true
    elif [ -r "$libstdcpp" ] && ! LC_ALL=C grep -aFq "$required_cxx" "$libstdcpp"; then
        COMPAT=true
    elif [ -z "$glibc" ] || [ ! -r "$libstdcpp" ]; then
        echo "Warning: incomplete Linux runtime detection. Keeping current packages." >&2
    fi

    if [ "$COMPAT" != true ] || [ "$ARCH:$ENGINE_VARIANT" != x86_64:large ]; then
        return 0
    fi
    if [ "$1" = "--confirmed-limited" ] && [ -t 0 ]; then
        return 0
    fi
    cat >&2 <<EOF_WARNING

WARNING: Limited engine compatibility on x86_64 (glibc ${glibc:-unknown})

The v4.4.1 large package needs glibc 2.38 and GLIBCXX_3.4.32 for full support.
MAME and some chess engines may fail to start with the detected libraries.
EOF_WARNING
    if [ ! -t 0 ]; then
        echo "Error: non-interactive installation cancelled. Run again with small for Bookworm." >&2
        return 1
    fi
    case "$2" in
        main)
            echo "Small keeps existing engines. Large backs them up and reinstalls them." >&2 ;;
        updater)
            echo "A large update stops before replacing files if MAME fails its startup check." >&2 ;;
    esac
    cat >&2 <<EOF_OPTIONS

  1. Use the small package (recommended)
  2. Install the latest large package (v4.4.1) despite library requirements
  3. Cancel installation

EOF_OPTIONS
    while true; do
        printf 'Selection [1]: ' >&2
        IFS= read -r choice || choice=3
        case "$choice" in
            ""|1) ENGINE_VARIANT=small; return 0 ;;
            2) return 0 ;;
            3) echo "Installation cancelled." >&2; return 1 ;;
            *) echo "Enter 1, 2 or 3." >&2 ;;
        esac
    done
}
# END engine selection

# This script can run before the repository exists. Decide before apt or backup.
ENGINE_CONFIRMATION=
if [ "$SKIP_ENGINES" = false ] && [ "$ENGINE_VARIANT" = large ]; then
    ARCH=$(uname -m)
    if [ "$ARCH" = x86_64 ]; then
        select_engine_package "" main || exit 1
        if [ "$COMPAT" = true ] && [ "$ENGINE_VARIANT" = large ]; then
            ENGINE_CONFIRMATION=--confirmed-limited
        fi
    fi
fi

if [ "$SKIP_UPDATE" = false ]; then
    echo "starting by upgrading system before installing picochess"
    DEBIAN_FRONTEND=noninteractive apt update && DEBIAN_FRONTEND=noninteractive apt upgrade -y
else
    echo "Skipping system update because 'pico' parameter was given."
    echo "Updating Picochess but not system"
fi

#
# INSTALLING NEEDED SYSTEM LIBRARIES BEFORE BACKUP SECTION
#
echo " ------------------------- "
echo "installing needed libraries"
YDOTOOL_INSTALLED=false
YDOTOOL_RELOGIN_REQUIRED=false
apt -y install git sox unzip wget libtcl8.6 telnet libglib2.0-dev i2c-tools
apt -y install avahi-daemon avahi-discover libnss-mdns
apt -y install vorbis-tools
apt -y install python3 python3-pip
apt -y install python3-dev
apt -y install python3-pyaudio portaudio19-dev
apt -y install python3-venv
apt -y install libffi-dev libssl-dev
apt -y install tk tcl libtcl8.6
# native Python sound support
apt -y install libsndfile1 libportaudio2
# hide mouse cursor for kiosk mode
apt -y install unclutter
# for mame_emulation we need xdotool (X11) and ydotool (Wayland-compatible key injection)
apt -y install xdotool
if apt-cache show ydotool >/dev/null 2>&1; then
    if apt -y install ydotool; then
        YDOTOOL_INSTALLED=true
    else
        echo "Warning: failed to install package 'ydotool'; continuing without it." >&2
    fi
elif command -v ydotool >/dev/null 2>&1 && command -v ydotoold >/dev/null 2>&1; then
    YDOTOOL_INSTALLED=true
    echo "Info: using existing ydotool installation from PATH."
else
    echo "Warning: package 'ydotool' not available in apt and no existing ydotool installation found; skipping."
    echo "Info: Wayland runtime window switching may require ydotool."
    echo "Info: If needed, run ./install-ydotool.sh"
fi
if [ "$YDOTOOL_INSTALLED" = true ]; then
    echo "Configuring ydotool for install user '$INSTALL_USER'..."
    if getent group input >/dev/null 2>&1; then
        case " $(id -nG "$INSTALL_USER" 2>/dev/null) " in
            *" input "*) ;;
            *)
                usermod -aG input "$INSTALL_USER"
                YDOTOOL_RELOGIN_REQUIRED=true
                ;;
        esac
    else
        echo "Warning: group 'input' not found; ydotool may not be able to access /dev/uinput." >&2
    fi

    YDOTOOL_SERVICE_FILE=""
    if [ -f /usr/lib/systemd/user/ydotool.service ]; then
        YDOTOOL_SERVICE_FILE=/usr/lib/systemd/user/ydotool.service
    elif [ -f /lib/systemd/user/ydotool.service ]; then
        YDOTOOL_SERVICE_FILE=/lib/systemd/user/ydotool.service
    fi

    if [ -n "$YDOTOOL_SERVICE_FILE" ]; then
        sudo -u "$INSTALL_USER" mkdir -p "$INSTALL_USER_HOME/.config/systemd/user/default.target.wants"
        sudo -u "$INSTALL_USER" ln -sf \
            "$YDOTOOL_SERVICE_FILE" \
            "$INSTALL_USER_HOME/.config/systemd/user/default.target.wants/ydotool.service"
    else
        echo "Warning: ydotool.service not found; installed ydotool without enabling its user service." >&2
    fi
fi
# following lines are for running leela-chess-zero
apt -y install libopenblas-dev
# following lines are for building leela-chess-zero
# apt -y install ninja-build meson
# apt -y install build-essential cmake protobuf-compiler
# MAME runtime libraries (also needed on minimal OS images).
apt -y install libsdl2-2.0-0 libsdl2-ttf-2.0-0 qt5ct
# Randy's x86_64 MAME 0.289 build links against Qt 6.
if [ "$(uname -m)" = "x86_64" ]; then
    apt -y install libqt6gui6 libqt6widgets6
fi
# following needed for backup to work
apt -y install rsync
# following needed for pydub AudioSegment to work in PicoTalker
# apt -y install ffmpeg

# for backward compatibility with old installations where git was uses as root
# this is temporary and should be removed when testers have updated at least once
echo " --------------------------------------------------- "
echo "System updates done - Starting Picochess installation"
echo " --------------------------------------------------- "
if [ -d "$REPO_DIR" ]; then
    chown -R "$INSTALL_USER:$INSTALL_USER" "$REPO_DIR"
    sudo -u "$INSTALL_USER" git config --global --add safe.directory "$REPO_DIR"
fi

# BACKUP section starts
###############################################################################
# Fast Incremental Backup & Git Reset Script for $REPO_DIR
# - Maintains a single backup in $BACKUP_DIR
# - Uses rsync to copy only changed files
# - Excludes 'engines/' and 'mame/' from backup
# - Preserves untracked files outside excluded folders
###############################################################################

# Only attempt backup if $REPO_DIR exists
if [ -d "$REPO_DIR" ]; then
    cd "$REPO_DIR" || exit 1

    # Determine Git state
    CURRENT_BRANCH=$(sudo -u "$INSTALL_USER" git rev-parse --abbrev-ref HEAD)
    DETACHED_TAG=$(sudo -u "$INSTALL_USER" git describe --tags --exact-match 2>/dev/null)

    # Only do backup for master branch or detached tag
    if [ "$CURRENT_BRANCH" = "$BRANCH" ] || [ "$CURRENT_BRANCH" = "HEAD" ]; then
        echo "Starting backup (runs only for master branch or detached tag)..."

        # Create required directories
        mkdir -p "$WORKING_COPY_DIR" "$UNTRACKED_DIR"
        # Ensure backup tree is writable by install user before rsync.
        # This avoids rsync/chgrp errors when previous runs created root-owned paths.
        chown -R "$INSTALL_USER:$INSTALL_USER" "$BACKUP_DIR_BASE"
        echo "Creating backup in: $BACKUP_DIR"

        # === Save Git diff of local changes ===
        if [ -d "$REPO_DIR/.git" ]; then
            echo "Saving git diff..."
            sudo -u "$INSTALL_USER" git diff > "$BACKUP_DIR/local_changes.diff"
            chown "$INSTALL_USER:$INSTALL_USER" "$BACKUP_DIR/local_changes.diff"

            # Save untracked files (excluding engines/)
            echo "Backing up untracked files..."
            rm -rf "$UNTRACKED_DIR"/*
            sudo -u "$INSTALL_USER" git ls-files --others --exclude-standard | while read -r file; do
                case "$file" in
                    engines/aarch64/*|engines/x86_64/*|engines/lc0_weights/*|engines/mame_emulation/*) continue ;;
                esac
                mkdir -p "$UNTRACKED_DIR/$(dirname "$file")"
                cp -p "$file" "$UNTRACKED_DIR/$file"
            done
            chown "$INSTALL_USER:$INSTALL_USER" "$UNTRACKED_DIR"
        else
            echo "No Git repository found to backup. Doing only rsync of working directory."
        fi

        # Sync working copy excluding .git, engines/, and mame_emulation/
        cd "$REPO_DIR" || exit 1
        echo "Syncing working directory..."
        sudo -u "$INSTALL_USER" rsync -a --delete --info=progress2 \
            --exclude='.git/' \
            --exclude='engines/aarch64/' \
            --exclude='engines/x86_64/' \
            --exclude='engines/lc0_weights/' \
            --exclude='engines/mame_emulation/' \
            ./ "$WORKING_COPY_DIR/"

        echo "Backup safely stored at: $BACKUP_DIR"

    else
        echo "Branch tester detected ('$CURRENT_BRANCH') — skipping backup to speed up update."
    fi
else
    echo "No $REPO_DIR directory found — skipping backup."
fi

# BACKUP section ends

# GIT UPDATE section starts
###############################################################################
echo " ------- "
if [ -d "$REPO_DIR/.git" ]; then
    cd "$REPO_DIR" || exit 1
    CURRENT_BRANCH=$(sudo -u "$INSTALL_USER" git rev-parse --abbrev-ref HEAD)
    DETACHED_TAG=$(sudo -u "$INSTALL_USER" git describe --tags --exact-match 2>/dev/null)

    if [ "$FORCE_MASTER" = true ]; then
        echo "Switching checkout to latest official master version..."
        sudo -u "$INSTALL_USER" git fetch origin
        sudo -u "$INSTALL_USER" git rev-parse --verify "origin/$BRANCH" >/dev/null || {
            echo "ERROR: origin/$BRANCH not found. Cannot switch to master." >&2
            exit 1
        }
        sudo -u "$INSTALL_USER" git checkout -f -B "$BRANCH" "origin/$BRANCH"
        sudo -u "$INSTALL_USER" git reset --hard "origin/$BRANCH"

    elif [ "$CURRENT_BRANCH" = "HEAD" ]; then
        if [ -n "$DETACHED_TAG" ]; then
            echo "Detached tag '$DETACHED_TAG' detected — forcing reset..."
            sudo -u "$INSTALL_USER" git fetch --tags origin
            sudo -u "$INSTALL_USER" git checkout "$DETACHED_TAG"
            sudo -u "$INSTALL_USER" git reset --hard "$DETACHED_TAG"
        else
            echo "Detached HEAD without tag — no forced update."
        fi

    elif [ "$CURRENT_BRANCH" = "$BRANCH" ]; then
        echo "On master branch — forcing update to latest official version..."
        sudo -u "$INSTALL_USER" git fetch origin
        sudo -u "$INSTALL_USER" git reset --hard "origin/$BRANCH"

    else
        echo "On development branch '$CURRENT_BRANCH' — doing a safe pull..."
        sudo -u "$INSTALL_USER" git fetch origin
        sudo -u "$INSTALL_USER" git pull --no-rebase origin "$CURRENT_BRANCH" || {
            echo "WARNING: Git pull failed on branch '$CURRENT_BRANCH'. Check your local changes."
        }
    fi

else
    echo "No git repo found — fetching picochess... cloning using install user"
    mkdir -p "$(dirname "$REPO_DIR")"
    chown "$INSTALL_USER:$INSTALL_USER" "$(dirname "$REPO_DIR")"
    sudo -u "$INSTALL_USER" git clone https://github.com/JohanSjoblom/picochess "$REPO_DIR"
    cd "$REPO_DIR" || exit 1
fi
echo " ------- "
# GIT UPDATE section ends

# Upload directory
if [ -d "$REPO_DIR/games/uploads" ]; then
    echo "upload dir already exists - making sure install user is owner"
    chown -R "$INSTALL_USER:$INSTALL_USER" "$REPO_DIR/games/uploads"
else
    echo "creating uploads dir for install user"
    sudo -u "$INSTALL_USER" mkdir "$REPO_DIR/games/uploads"
fi

# install engines as install user if needed
if [ "$SKIP_ENGINES" = true ]; then
    echo "Skipping engine installation (noengines flag set)."
elif [ -f install-engines.sh ]; then
    cd "$REPO_DIR" || exit 1
    chmod +x install-engines.sh 2>/dev/null
    ARCH_DIR="$REPO_DIR/engines/$(uname -m)"
    ENGINES_PRESENT=false
    if [ -d "$ARCH_DIR" ] && find "$ARCH_DIR" -mindepth 1 -type f -print -quit | grep -q .; then
        ENGINES_PRESENT=true
    fi
    if [ "$ENGINES_PRESENT" = true ]; then
        if [ "$EXPLICIT_ENGINE_VARIANT" = true ] && [ "$ENGINE_VARIANT" = "large" ]; then
            echo "Engines present for $(uname -m) and variant explicitly requested ($ENGINE_VARIANT)"
            if [ -f move-engines-to-backup.sh ]; then
                chmod +x move-engines-to-backup.sh 2>/dev/null
                echo "Backing up existing engines"
                sudo -u "$INSTALL_USER" ./move-engines-to-backup.sh
            else
                echo "move-engines-to-backup.sh missing — proceeding without backup." >&2
            fi
            echo "Installing engines variant: $ENGINE_VARIANT"
            sudo -u "$INSTALL_USER" ./install-engines.sh "$ENGINE_VARIANT" ${ENGINE_CONFIRMATION:+"$ENGINE_CONFIRMATION"} || exit 1
        else
            echo "Engines already installed for $(uname -m); preserving existing resources (no large reinstall requested)"
        fi
    else
        echo "No engines detected for $(uname -m) - installing variant: $ENGINE_VARIANT"
        sudo -u "$INSTALL_USER" ./install-engines.sh "$ENGINE_VARIANT" ${ENGINE_CONFIRMATION:+"$ENGINE_CONFIRMATION"} || exit 1
    fi
else
    echo "install-engines.sh missing — cannot install engines."
fi

# Remove empty gamesdb placeholder (only tcscid symlink) to allow reinstall
if [ -d "$REPO_DIR/gamesdb" ]; then
    GAMESDB_ENTRY_COUNT=$(find "$REPO_DIR/gamesdb" -mindepth 1 -maxdepth 1 -print | wc -l)
    if [ "$GAMESDB_ENTRY_COUNT" -eq 1 ] && [ -L "$REPO_DIR/gamesdb/tcscid" ]; then
        echo "gamesdb contains only tcscid symlink - removing placeholder"
        rm -f "$REPO_DIR/gamesdb/tcscid"
        rmdir "$REPO_DIR/gamesdb" 2>/dev/null || true
    fi
fi

# backup existing books/gamesdb before replacing with downloaded resources
if [ -d "$REPO_DIR/books" ] || [ -d "$REPO_DIR/gamesdb" ]; then
    BACKUP_TARGET="$INSTALL_USER_HOME/pico_backups/current/books_games_backup"
    if [ -d "$BACKUP_TARGET" ]; then
        echo "books/gamesdb backup already exists - skipping backup"
    elif [ -f move-books-games-to-backup.sh ]; then
        cd "$REPO_DIR" || exit 1
        chmod +x move-books-games-to-backup.sh 2>/dev/null
        echo "Backing up existing books/gamesdb resources"
        sudo -u "$INSTALL_USER" ./move-books-games-to-backup.sh
    else
        echo "move-books-games-to-backup.sh missing — cannot back up books/gamesdb."
    fi
fi

# install books/games resources as install user (downloads if missing)
if [ -f install-books-games.sh ]; then
    cd "$REPO_DIR" || exit 1
    chmod +x install-books-games.sh 2>/dev/null
    echo "Installing books and games resources"
    sudo -u "$INSTALL_USER" ./install-books-games.sh
else
    echo "install-books-games.sh missing — cannot install books/games resources."
fi

# Ensure engines folder belongs to install user (in case user ran install-engines with sudo)
if [ -d "$REPO_DIR/engines" ]; then
    echo "Fixing ownership for engines folder..."
    chown -R "$INSTALL_USER:$INSTALL_USER" "$REPO_DIR/engines" 2>/dev/null || true
fi

if [ -d "$REPO_DIR/logs" ]; then
    echo "logs dir already exists - making sure install user is owner"
    chown -R "$INSTALL_USER:$INSTALL_USER" "$REPO_DIR/logs"
else
    echo "creating logs dir for install user"
    sudo -u "$INSTALL_USER" mkdir "$REPO_DIR/logs"
fi

echo " ------- "
if [ -d "$REPO_DIR/venv" ]; then
    echo "venv already exists - making sure install user is owner and group"
    chown -R "$INSTALL_USER" "$REPO_DIR/venv"
    chgrp -R "$INSTALL_USER" "$REPO_DIR/venv"
else
    echo "creating virtual Python env named venv"
    sudo -u "$INSTALL_USER" python3 -m venv "$REPO_DIR/venv"
fi
VENV_PYTHON="$REPO_DIR/venv/bin/python"
if [ -x "$VENV_PYTHON" ]; then
    if ! sudo -u "$INSTALL_USER" "$VENV_PYTHON" -m pip --version >/dev/null 2>&1; then
        echo "pip missing in venv - bootstrapping with ensurepip"
        sudo -u "$INSTALL_USER" "$VENV_PYTHON" -m ensurepip --upgrade >/dev/null 2>&1 || true
    fi
fi

# picochess.ini
# shellcheck source=install-managed-files.sh
. "$REPO_DIR/install-managed-files.sh"
INI_PROFILE=$(select_ini_profile \
    "$INSTALL_DGTPI" "$INSTALL_DGT3000" "$RESET_SETTINGS" "$REPO_DIR/picochess.ini")
if [ "$RESET_SETTINGS" = true ] && [ "$INSTALL_DGTPI" != true ] && \
        [ "$INSTALL_DGT3000" != true ] && [ "$INI_PROFILE" = dgtpi ]; then
    echo "Reset mode detected an existing DGTPi configuration."
    echo "Use the dgt3000 flag to override this for a standalone DGT3000."
fi

if [ "$INI_PROFILE" = dgtpi ]; then
    DEFAULT_INI="$REPO_DIR/picochess.ini.example-dgtpi-clock"
else
    DEFAULT_INI="$REPO_DIR/picochess.ini.example-web-$(uname -m)"
fi

if [ "$RESET_SETTINGS" = true ]; then
    replace_managed_file \
        "$DEFAULT_INI" \
        "$REPO_DIR/picochess.ini" \
        "$REPO_DIR/picochess.ini.backup" \
        false false "$INSTALL_USER" || exit 1
elif [ -f "$REPO_DIR/picochess.ini" ]; then
    echo "picochess.ini already existed - no changes done"
else
    cd "$REPO_DIR"
    cp "$DEFAULT_INI" "$REPO_DIR/picochess.ini"
    chown "$INSTALL_USER" "$REPO_DIR/picochess.ini"
fi
if [ "$INSTALL_DGTPI" = true ] && [ -f "$REPO_DIR/picochess.ini" ]; then
    echo "Applying DGTPi defaults to picochess.ini"
    set_ini_setting "$REPO_DIR/picochess.ini" "dgtpi" "True"
    chown "$INSTALL_USER" "$REPO_DIR/picochess.ini"
elif [ "$INSTALL_DGT3000" = true ] && [ -f "$REPO_DIR/picochess.ini" ]; then
    echo "Applying standalone DGT3000 defaults to picochess.ini"
    set_ini_setting "$REPO_DIR/picochess.ini" "dgtpi" "False"
    chown "$INSTALL_USER" "$REPO_DIR/picochess.ini"
fi

# Decide on PipeWire ALSA only after picochess.ini exists so fresh-install profile defaults apply.
audio_backend_setting=$(awk -F '=' '
    /^[[:space:]]*#/ {next}
    /^[[:space:]]*audio-backend[[:space:]]*=/ {
        value=$2
        gsub(/[[:space:]]/, "", value)
        print value
        exit
    }
' "$REPO_DIR/picochess.ini" 2>/dev/null)
audio_backend_setting=$(printf "%s" "$audio_backend_setting" | tr '[:upper:]' '[:lower:]')
if [ "$audio_backend_setting" = "sox" ]; then
    echo "Skipping pipewire-alsa install because audio-backend=sox."
else
    apt -y install pipewire-alsa
fi

# no copying of example engines.ini - they are in resource files

# initialize other ini files like voices.ini... etc
# copy in the default files - ini files should not be in repository
if [ -f "$REPO_DIR/talker/voices/voices.ini" ]; then
    echo "voices.ini already existed - no changes done"
else
    cd "$REPO_DIR"
    cp voices-example.ini "$REPO_DIR/talker/voices/voices.ini"
    chown "$INSTALL_USER" "$REPO_DIR/talker/voices/voices.ini"
fi

# Install DGTPi clock support, or remove legacy GPIO support when the explicit
# standalone DGT3000 profile is selected.
if [ "$INSTALL_DGTPI" = true ]; then
    echo "DGTPi flag set - installing DGTPi clock support"
    configure_dgtpi_clock_timing
    if [ -f "$REPO_DIR/install-dgtpi-clock.sh" ]; then
        cd "$REPO_DIR" || exit 1
        chmod +x install-dgtpi-clock.sh 2>/dev/null
        ./install-dgtpi-clock.sh
    else
        echo "Warning: install-dgtpi-clock.sh not found; skipping DGTPi clock install" >&2
    fi
elif [ "$INSTALL_DGT3000" = true ]; then
    echo "Standalone DGT3000 flag set - removing legacy DGTPi GPIO support"
    remove_dgtpi_clock_support || exit 1
else
    echo "DGTPi flag not set - skipping DGTPi clock install"
fi

# Install Bluetooth unblock service for Pi3 on request.
if [ "$INSTALL_PI3_BT" = true ]; then
    echo "PI3 flag set - installing Bluetooth unblock service"
    if [ -f "$REPO_DIR/etc/unblock-bt.service" ]; then
        cp "$REPO_DIR/etc/unblock-bt.service" /etc/systemd/system/
        systemctl daemon-reload
        systemctl enable unblock-bt.service
    else
        echo "Warning: $REPO_DIR/etc/unblock-bt.service not found; skipping" >&2
    fi
else
    echo "PI3 flag not set - skipping Bluetooth unblock service install"
fi

# Install kiosk autologin and autostart on request.
if [ "$INSTALL_KIOSK" = true ]; then
    echo "Kiosk flag set - installing kiosk autologin/autostart"
    if [ -f "$REPO_DIR/install-kiosk.sh" ]; then
        cd "$REPO_DIR" || exit 1
        chmod +x install-kiosk.sh 2>/dev/null
        ./install-kiosk.sh
    else
        echo "Warning: install-kiosk.sh not found; skipping kiosk install" >&2
    fi
else
    echo "Kiosk flag not set - skipping kiosk install"
fi

# Refresh an existing home-directory kiosk during every normal update without
# enabling kiosk mode on systems that do not use it. Explicit reset creates the
# current kiosk even when the deployed copy is missing and overrides opt-out.
KIOSK_TARGET="$INSTALL_USER_HOME/kiosk.sh"
if [ "$RESET_SETTINGS" = true ] || [ -f "$KIOSK_TARGET" ]; then
    if [ "$RESET_SETTINGS" = true ]; then
        RESPECT_KIOSK_MARKER=false
    else
        RESPECT_KIOSK_MARKER=true
    fi
    replace_managed_file \
        "$REPO_DIR/kiosk.sh" \
        "$KIOSK_TARGET" \
        "$KIOSK_TARGET.backup" \
        "$RESPECT_KIOSK_MARKER" true "$INSTALL_USER" || exit 1
fi

# Python module check
echo " ------- "
echo "checking required python modules..."
cd "$REPO_DIR"
sudo -u "$INSTALL_USER" "$REPO_DIR/venv/bin/python" -m pip install --upgrade pip
sudo -u "$INSTALL_USER" "$REPO_DIR/venv/bin/python" -m pip install --upgrade -r requirements.txt

echo " ------- "
echo "setting up picochess, gamesdb, and update services"
cp etc/picochess.service /etc/systemd/system/
INSTALL_USER_ID=$(id -u "$INSTALL_USER" 2>/dev/null || true)
if [ -n "$INSTALL_USER_ID" ]; then
    sed -i \
        -e "s|^Environment=\"XAUTHORITY=.*\"|Environment=\"XAUTHORITY=$INSTALL_USER_HOME/.Xauthority\"|" \
        -e "s|^Environment=\"XDG_RUNTIME_DIR=.*\"|Environment=\"XDG_RUNTIME_DIR=/run/user/$INSTALL_USER_ID\"|" \
        -e "s|^User=.*|User=$INSTALL_USER|" \
        -e "s|^Group=.*|Group=$INSTALL_USER|" \
        /etc/systemd/system/picochess.service
fi
ln -sf "$REPO_DIR/gamesdb/$(uname -m)/tcscid" "$REPO_DIR/gamesdb/tcscid"
cp etc/gamesdb.service /etc/systemd/system/
cp etc/picochess-update.service /etc/systemd/system/
cp etc/run-picochess-if-flagged.sh /usr/local/bin/
chmod +x /usr/local/bin/run-picochess-if-flagged.sh
# output of these util scripts are used directly in the update python code
# but developers can also use them as utilities from command line
chmod +x "$REPO_DIR/check-update-status.sh"
chmod +x "$REPO_DIR/check-git-status.sh"
chmod +x "$REPO_DIR/check-git-tags.sh"
chmod +x "$REPO_DIR/move-engines-to-backup.sh"
chmod +x "$REPO_DIR/restore-engines-from-backup.sh"
# script to help check if feature branches have added or reduced pylint errors/warnings
# see pylint-check.sh for more info
chmod +x "$REPO_DIR/pylint-check.sh"
touch /var/log/picochess-update.log /var/log/picochess-last-update
chown root:root /var/log/picochess-*
systemctl daemon-reload
systemctl enable picochess.service
systemctl enable gamesdb.service
systemctl enable picochess-update.service

# setcap for DGT board, bluetooth etc
echo " ------- setcap start ------- "
echo "after each system update we need to rerun the cap_net rights"
echo "giving bluetooth rights so that communication works to DGT board etc"
# dynamically detect the Python binary in the venv
VENV_PYTHON=$(readlink -f "$REPO_DIR/venv/bin/python")
echo "Debug: Using venv python at $VENV_PYTHON"
# get python version string like python3.13
PYVER=$($VENV_PYTHON -c 'import sys; print("python%d.%d" % sys.version_info[:2])')
echo "Debug: Detected python version: $PYVER"
# construct the path to bluepy-helper dynamically
BLUEPY_HELPER="$REPO_DIR/venv/lib/$PYVER/site-packages/bluepy/bluepy-helper"
echo "Debug: Bluepy helper path: $BLUEPY_HELPER"
ARCH=$(uname -m)
echo "Debug: Detected arch: $ARCH"
if [ "$ARCH" = "aarch64" ]; then
    # apply capabilities if the helper exists
    if [ -f "$BLUEPY_HELPER" ]; then
        setcap 'cap_net_raw,cap_net_admin+eip' "$BLUEPY_HELPER" || \
            echo "Warning: setcap failed for $BLUEPY_HELPER" >&2
    else
        echo "Warning: $BLUEPY_HELPER not found, skipping setcap" >&2
    fi
    # apply capabilities to venv python, continue even if it fails
    if [ -x "$VENV_PYTHON" ]; then
        setcap 'cap_sys_boot,cap_net_bind_service,cap_sys_rawio,cap_dac_override+eip' "$VENV_PYTHON" || \
            echo "Warning: setcap failed for $VENV_PYTHON" >&2
    else
        echo "Warning: venv python $VENV_PYTHON not found or not executable" >&2
    fi
elif [ "$ARCH" = "x86_64" ]; then
    # minimal capabilities for non-DGTPi installs (port 80)
    # apply capabilities if the helper exists
    if [ -f "$BLUEPY_HELPER" ]; then
        setcap 'cap_net_raw,cap_net_admin+eip' "$BLUEPY_HELPER" || \
            echo "Warning: setcap failed for $BLUEPY_HELPER" >&2
    else
        echo "Warning: $BLUEPY_HELPER not found, skipping setcap" >&2
    fi
    if [ -x "$VENV_PYTHON" ]; then
        setcap 'cap_sys_boot,cap_net_bind_service,cap_sys_rawio,cap_dac_override-eip' "$VENV_PYTHON" || \
            echo "Warning: setcap failed for $VENV_PYTHON" >&2
    else
        echo "Warning: venv python $VENV_PYTHON not found or not executable" >&2
    fi
    SYS_PYTHON=$(readlink -f "$(command -v python3 2>/dev/null)")
    if [ -n "$SYS_PYTHON" ] && [ -x "$SYS_PYTHON" ]; then
        setcap 'cap_net_bind_service=+ep' "$SYS_PYTHON" || \
            echo "Warning: setcap failed for $SYS_PYTHON" >&2
    else
        echo "Warning: system python3 not found or not executable" >&2
    fi
else
    echo "Warning: Unsupported arch '$ARCH', applying minimal net_bind_service only" >&2
    if [ -x "$VENV_PYTHON" ]; then
        setcap 'cap_net_bind_service=+ep' "$VENV_PYTHON" || \
            echo "Warning: setcap failed for $VENV_PYTHON" >&2
    else
        echo "Warning: venv python $VENV_PYTHON not found or not executable" >&2
    fi
fi
echo " ------- setcap end ------- "

# Bluetooth sudoers setup
echo " ------- "
echo "Setting up passwordless sudo for Bluetooth fix and DGT reconnect scripts"
for bt_script in \
    "$REPO_DIR/Fix_bluetooth.sh" \
    "$REPO_DIR/reconnect-dgt-bt.sh" \
    "$REPO_DIR/enable-bluetooth-fix.sh" \
    "$REPO_DIR/enable-dgt-bt-reconnect.sh"; do
    if [ -f "$bt_script" ]; then
        chmod +x "$bt_script"
    fi
done
if [ -f "$REPO_DIR/enable-bluetooth-fix.sh" ]; then
    SUDO_USER="$INSTALL_USER" "$REPO_DIR/enable-bluetooth-fix.sh" || \
        echo "Warning: enable-bluetooth-fix.sh failed; Fix BT menu item may require manual setup." >&2
else
    echo "Warning: enable-bluetooth-fix.sh not found; skipping." >&2
fi
if [ -f "$REPO_DIR/enable-dgt-bt-reconnect.sh" ]; then
    SUDO_USER="$INSTALL_USER" "$REPO_DIR/enable-dgt-bt-reconnect.sh" || \
        echo "Warning: enable-dgt-bt-reconnect.sh failed; Reconnect DGT menu item may require manual setup." >&2
else
    echo "Warning: enable-dgt-bt-reconnect.sh not found; skipping." >&2
fi

# backup folder ownership fix
echo "Fixing ownership for backup folders - in case user has run install-engines as sudo"
chown -R "$INSTALL_USER:$INSTALL_USER" "$BACKUP_DIR_BASE" 2>/dev/null || true

echo "Picochess installation complete. Please reboot"
if [ "$YDOTOOL_INSTALLED" = true ] && [ "$YDOTOOL_RELOGIN_REQUIRED" = true ]; then
    echo "ydotool note: reboot or log out/in so user '$INSTALL_USER' picks up the new input-group membership."
fi
if [ "$INSTALL_DGTPI" = true ]; then
    echo "DGTPi note: clock service and boot clock timing were configured."
elif [ "$INSTALL_DGT3000" = true ]; then
    echo "DGT3000 note: using eboard clock communication; DGTPi support was not enabled."
else
    echo "NOTE: If you are on DGTPi clock hardware, rerun this installer with the dgtpi parameter."
fi
echo "After reboot open a browser to localhost"
echo "If you have a DGT board you need to change the board type"
echo "in the picochess.ini like this: board-type = dgt"
echo "Other board types are also supported - see the picochess.ini file"
echo " ------- "
echo "In case of problems have a look in the log $REPO_DIR/logs/picochess.log"
echo "You can rerun this installation whenever you want to update your system"
echo "Use the parameter pico if you want to skip system update"

exit 0
