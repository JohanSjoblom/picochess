#!/bin/sh
# install-engines.sh – Download and extract chess engines if missing
# POSIX-compliant
#
# Run this as normal user, not as sudo
#

# Release assets are pinned by SHA-256. When an asset is re-uploaded or a new
# release is used, update its *_SHA256 value from the release SHA256SUMS.
verify_sha256() {
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum "$1" | cut -d' ' -f1)
    elif command -v shasum >/dev/null 2>&1; then
        actual=$(shasum -a 256 "$1" | cut -d' ' -f1)
    else
        echo "Error: need sha256sum or shasum to verify $1" >&2
        return 1
    fi
    if [ "$actual" != "$2" ]; then
        echo "Error: SHA-256 mismatch for $1 (expected $2, got $actual)" >&2
        return 1
    fi
}

# Create the target only once the archive verifies and remove it if extraction fails,
# so a failed install leaves no directory that makes the next run skip the package.
# Returns 2 when the target was left untouched, so callers restore a backup only after
# extraction started (status 1).
extract_verified() {
    verify_sha256 "$1" "$2" || return 2
    extract_created=
    if [ ! -d "$3" ]; then
        # A file or dangling link here makes mkdir fail; leave it untouched.
        mkdir -p "$3" || return 2
        extract_created=1
    fi
    tar -xzf "$1" -C "$3" && return 0
    # Remove only a partial extraction into a directory this call created.
    [ -n "$extract_created" ] && rm -rf "$3"
    return 1
}

usage() {
    cat <<EOF
Usage: $0 [small|large]

Options:
  small   Install the minimum engine bundle for your architecture (aarch64 or x86_64).
  large   Install the larger engine bundle for your architecture (aarch64 or x86_64).

Notes:
  - Package choice controls contents and download size, independently of headless or desktop use.
  - "lite" is a deprecated alias for "large".
  - Older Linux runtimes use historical small packs. On x86_64, large requires confirmation.
  - Script only installs engines when the target directories are missing.
  - For an existing installation, use ./update-engines.py large to keep ROMs and menu selections.
  - To force a reinstall, first run move-engines-to-backup.sh.
  - You must specify either "small" or "large".

Example:
  ./install-engines.sh large
EOF
    exit "${1:-0}"
}

if [ $# -eq 0 ]; then
    usage 1
fi

select_only=false
case "$1" in
    --select-only)
        select_only=true
        shift
        ;;
    -h|--help|help)
        usage 0
        ;;
esac

ENGINE_VARIANT=$1
ENGINE_VARIANT=$(printf "%s" "$ENGINE_VARIANT" | tr '[:upper:]' '[:lower:]')
if [ "$ENGINE_VARIANT" = "lite" ]; then
    echo 'Warning: engine package "lite" is deprecated; use "large" instead.' >&2
    ENGINE_VARIANT="large"
fi
if [ "$ENGINE_VARIANT" != "small" ] && [ "$ENGINE_VARIANT" != "large" ]; then
    usage 1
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
TMP_DIR="$BACKUP_DIR_BASE/current/tmp"

REPO_DIR=${REPO_DIR:-/opt/picochess}
RESTORE_SCRIPT="$REPO_DIR/restore-engines-from-backup.sh"
ENGINES_DIR="$REPO_DIR/engines"

if [ ! -d "$REPO_DIR" ]; then
    echo "Repository directory $REPO_DIR not found. Aborting." 1>&2
    exit 1
fi

cd "$REPO_DIR" || {
    echo "Failed to enter repository directory $REPO_DIR." 1>&2
    exit 1
}

[ "$select_only" = true ] || echo "Checking architecture..."
ARCH=$(uname -m)

# --- Unsupported -------------------------------------------------------------
if [ "$ARCH" != "aarch64" ] && [ "$ARCH" != "x86_64" ]; then
    echo "Unsupported architecture: $ARCH"
    exit 2
fi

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
    # Compare numeric components, including versions such as 2.9 and 2.100.
    if [ -n "$glibc" ]; then
        major=${glibc%.*}
        minor=${glibc#*.}
        if [ "$major" -lt 2 ] || { [ "$major" -eq 2 ] && [ "$minor" -lt 34 ]; }; then
            echo "Error: glibc $glibc is too old. Even the historical engines need glibc 2.34." >&2
            return 1
        fi
    fi
    if [ -r "$libstdcpp" ] && ! LC_ALL=C grep -aFq GLIBCXX_3.4.30 "$libstdcpp"; then
        echo "Error: even the historical engines need libstdc++ with GLIBCXX_3.4.30." >&2
        return 1
    fi
    if [ -n "$glibc" ] && [ "$major" -eq 2 ] && [ "$minor" -lt 38 ]; then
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

if [ "$select_only" = true ]; then
    select_engine_package "" updater || exit 1
    echo "$ENGINE_VARIANT"
    exit 0
fi
# The boot updater distinguishes incompatible runtimes from transient errors.
select_engine_package "${2:-}" standalone || exit 3
if [ "$COMPAT" = true ] && [ "$ARCH:$ENGINE_VARIANT" = x86_64:large ]; then
    echo "Using v4.4.1 x86_64 large resources despite library requirements."
elif [ "$COMPAT" = true ]; then
    echo "Using historical $ARCH $ENGINE_VARIANT resources for older Linux (glibc ${glibc:-unknown})."
    echo "The historical packs require at least glibc 2.34 and GLIBCXX_3.4.30."
fi

mkdir -p "$ENGINES_DIR" || exit 1
mkdir -p "$TMP_DIR" || exit 1

# --- aarch64 -----------------------------------------------------------------
if [ "$ARCH" = "aarch64" ]; then
    echo "Detected architecture: aarch64 (variant: $ENGINE_VARIANT)"

    if [ ! -d "$ENGINES_DIR/aarch64" ]; then
        echo "No engines found for aarch64. Installing requested engine package..."

        if [ "$COMPAT" = true ] && [ "$ENGINE_VARIANT" = large ]; then
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/aarch64_engines_lite.tar.gz"
            ENGINE_SHA256="30bdb29eac30eccfeff6cfc42774dede65ea7c7f6072dd2a3c54bc7183ad100b"
        elif [ "$COMPAT" = true ]; then
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/engines-aarch64-small.tar.gz"
            ENGINE_SHA256="67b507c1301227d51ccbada952aa1df1adaa38dcff34ac8afb591da8cc82acf0"
        elif [ "$ENGINE_VARIANT" = large ]; then
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/engines-aarch64-large.tar.gz"
            ENGINE_SHA256="f5f3c5a9ee45ac5f09940f0521ab3945eba6a8487b9fc0a7f23ebbb703c2b73a"
        else
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/engines-aarch64-small.tar.gz"
            ENGINE_SHA256="c7dfbd25358b7935e6317f8c34d2ab97bd06cf7f568d1ad77009f1292dc8a9f3"
        fi
        TMPFILE="$TMP_DIR/${ENGINE_URL##*/}"
        ENGINE_DESC="aarch64 $ENGINE_VARIANT engine package"

        echo "Downloading $ENGINE_DESC..."
        if command -v curl >/dev/null 2>&1; then
            curl -L -o "$TMPFILE" "$ENGINE_URL" || exit 1
        elif command -v wget >/dev/null 2>&1; then
            wget -O "$TMPFILE" "$ENGINE_URL" || exit 1
        else
            echo "Error: need curl or wget to download" 1>&2
            exit 1
        fi

        echo "Extracting $ENGINE_DESC..."
        extract_verified "$TMPFILE" "${ENGINE_SHA256}" "$ENGINES_DIR/aarch64" || {
            extract_status=$?
            echo "Extraction failed for $ENGINE_DESC." 1>&2
            [ "$extract_status" -eq 1 ] && sh "$RESTORE_SCRIPT" arch "$ARCH"
            rm -f "$TMPFILE"
            exit 1
        }
        rm -f "$TMPFILE"

        echo "$ENGINE_DESC installed successfully."
    else
        echo "Engines for aarch64 already present."
    fi

    if [ "$ENGINE_VARIANT" = "large" ]; then
        if [ ! -d "$ENGINES_DIR/mame_emulation" ]; then
            echo "No MAME emulation files found. Installing package..."

            if [ "$COMPAT" = true ]; then
                MAME_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/aarch64_mame_lite.tar.gz"
                MAME_SHA256="7cb5ddaa01892d2831aad31bab39ff51b1553204dc35655c5e9a059ad9162f9d"
            else
                MAME_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/engines-mame-large.tar.gz"
                MAME_SHA256="9728dce5fa845615af0f7ac1c66e355e99f41db79eb673f7b0bdb32f294e890b"
            fi
            MAME_TMP="$TMP_DIR/${MAME_URL##*/}"

            echo "Downloading MAME emulation package..."
            if command -v curl >/dev/null 2>&1; then
                curl -L -o "$MAME_TMP" "$MAME_URL" || exit 1
            elif command -v wget >/dev/null 2>&1; then
                wget -O "$MAME_TMP" "$MAME_URL" || exit 1
            else
                echo "Error: need curl or wget to download" 1>&2
                exit 1
            fi

            echo "Extracting MAME emulation package..."
            extract_verified "$MAME_TMP" "${MAME_SHA256}" "$ENGINES_DIR/mame_emulation" || {
                echo "Extraction failed for MAME emulation package." 1>&2
                rm -f "$MAME_TMP"
                exit 1
            }
            rm -f "$MAME_TMP"

            echo "MAME emulation package installed successfully."
        else
            echo "MAME emulation files already present."
        fi
    else
        echo "Skipping MAME emulation package for small variant."
    fi

    if [ "$ENGINE_VARIANT" = "large" ]; then
        if [ ! -d "$ENGINES_DIR/rodent3" ]; then
            echo "No Rodent III files found. Installing package..."

            RODENT3_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/engines-rodent3-large.tar.gz"
            RODENT3_SHA256="2eb0a1980094442b81c3b424d651e1d2b67b4377a064e0de7076df37fd9c731b"
            RODENT3_TMP="$TMP_DIR/engines-rodent3-large.tar.gz"

            echo "Downloading Rodent III package..."
            if command -v curl >/dev/null 2>&1; then
                curl -L -o "$RODENT3_TMP" "$RODENT3_URL" || exit 1
            elif command -v wget >/dev/null 2>&1; then
                wget -O "$RODENT3_TMP" "$RODENT3_URL" || exit 1
            else
                echo "Error: need curl or wget to download" 1>&2
                exit 1
            fi

            echo "Extracting Rodent III package..."
            extract_verified "$RODENT3_TMP" "${RODENT3_SHA256}" "$ENGINES_DIR/rodent3" || {
                echo "Extraction failed for Rodent III package." 1>&2
                rm -f "$RODENT3_TMP"
                exit 1
            }
            rm -f "$RODENT3_TMP"

            echo "Rodent III package installed successfully."
        else
            echo "Rodent III files already present."
        fi

        if [ ! -d "$ENGINES_DIR/rodent4" ]; then
            echo "No Rodent IV files found. Installing package..."

            RODENT4_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/aarch64_rodent4_large.tar.gz"
            RODENT4_SHA256="68175699265c297fdc615bc9a91d7e18dd0b3f5687b2f5ad6c5f2ae8b7a31afd"
            RODENT4_TMP="$TMP_DIR/aarch64_rodent4_large.tar.gz"

            echo "Downloading Rodent IV package..."
            if command -v curl >/dev/null 2>&1; then
                curl -L -o "$RODENT4_TMP" "$RODENT4_URL" || exit 1
            elif command -v wget >/dev/null 2>&1; then
                wget -O "$RODENT4_TMP" "$RODENT4_URL" || exit 1
            else
                echo "Error: need curl or wget to download" 1>&2
                exit 1
            fi

            echo "Extracting Rodent IV package..."
            extract_verified "$RODENT4_TMP" "${RODENT4_SHA256}" "$ENGINES_DIR/rodent4" || {
                echo "Extraction failed for Rodent IV package." 1>&2
                rm -f "$RODENT4_TMP"
                exit 1
            }
            rm -f "$RODENT4_TMP"

            echo "Rodent IV package installed successfully."
        else
            echo "Rodent IV files already present."
        fi
    else
        echo "Skipping Rodent III and IV packages for small variant."
    fi
fi

# --- x86_64 ------------------------------------------------------------------
if [ "$ARCH" = "x86_64" ]; then
    echo "Detected architecture: x86_64 (variant: $ENGINE_VARIANT)"

    if [ ! -d "$ENGINES_DIR/x86_64" ]; then
        echo "No engines found for x86_64. Installing requested engine package..."

        if [ "$ENGINE_VARIANT" = large ]; then
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/x86_64_engines_large.tar.gz"
            ENGINE_SHA256="0daf5174329ae98d2cd0b1f02bd9f13a17fe02b1d8dc242149b2343e67171f36"
        elif [ "$COMPAT" = true ]; then
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/engines-x86_64-small.tar.gz"
            ENGINE_SHA256="2560234060a4807801b49fc8b312e9d8a374248ee63baa091826b99f9dc33816"
        else
            ENGINE_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/engines-x86_64-small.tar.gz"
            ENGINE_SHA256="065ddef4d073eaf181527a8fd2478281a56ce6f4a4f1b132ee141d72236cac52"
        fi
        TMPFILE="$TMP_DIR/${ENGINE_URL##*/}"
        ENGINE_DESC="x86_64 $ENGINE_VARIANT engine package"

        echo "Downloading $ENGINE_DESC..."
        if command -v curl >/dev/null 2>&1; then
            curl -L -o "$TMPFILE" "$ENGINE_URL" || exit 1
        elif command -v wget >/dev/null 2>&1; then
            wget -O "$TMPFILE" "$ENGINE_URL" || exit 1
        else
            echo "Error: need curl or wget to download" 1>&2
            exit 1
        fi

        echo "Extracting $ENGINE_DESC..."
        extract_verified "$TMPFILE" "${ENGINE_SHA256}" "$ENGINES_DIR/x86_64" || {
            extract_status=$?
            echo "Extraction failed for $ENGINE_DESC." 1>&2
            [ "$extract_status" -eq 1 ] && sh "$RESTORE_SCRIPT" arch "$ARCH"
            rm -f "$TMPFILE"
            exit 1
        }
        rm -f "$TMPFILE"

        echo "$ENGINE_DESC installed successfully."
    else
        echo "Engines for x86_64 already present."
    fi

    if [ "$ENGINE_VARIANT" = "large" ]; then
        if [ ! -d "$ENGINES_DIR/mame_emulation" ]; then
            echo "No MAME emulation files found. Installing package..."

            MAME_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/x86_64_mame_large.tar.gz"
            MAME_SHA256="09b6082ef60126ec0c44eaa5236ed732741f378b89f85d831b173532e3a44de4"
            MAME_TMP="$TMP_DIR/${MAME_URL##*/}"

            echo "Downloading MAME emulation package..."
            if command -v curl >/dev/null 2>&1; then
                curl -L -o "$MAME_TMP" "$MAME_URL" || exit 1
            elif command -v wget >/dev/null 2>&1; then
                wget -O "$MAME_TMP" "$MAME_URL" || exit 1
            else
                echo "Error: need curl or wget to download" 1>&2
                exit 1
            fi

            echo "Extracting MAME emulation package..."
            extract_verified "$MAME_TMP" "${MAME_SHA256}" "$ENGINES_DIR/mame_emulation" || {
                echo "Extraction failed for MAME emulation package." 1>&2
                rm -f "$MAME_TMP"
                exit 1
            }
            rm -f "$MAME_TMP"

            echo "MAME emulation package installed successfully."
        else
            echo "MAME emulation files already present."
        fi
    else
        echo "Skipping MAME emulation package for small variant."
    fi

    if [ "$ENGINE_VARIANT" = "large" ]; then
        if [ ! -d "$ENGINES_DIR/rodent3" ]; then
            echo "No Rodent III files found. Installing package..."

            RODENT3_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/x86_64_rodent3_large.tar.gz"
            RODENT3_SHA256="76b85a6b99164dae065c1f21cfb308ed2b3a1070fa84837690ab124b05d3d450"
            RODENT3_TMP="$TMP_DIR/x86_64_rodent3_large.tar.gz"

            echo "Downloading Rodent III package..."
            if command -v curl >/dev/null 2>&1; then
                curl -L -o "$RODENT3_TMP" "$RODENT3_URL" || exit 1
            elif command -v wget >/dev/null 2>&1; then
                wget -O "$RODENT3_TMP" "$RODENT3_URL" || exit 1
            else
                echo "Error: need curl or wget to download" 1>&2
                exit 1
            fi

            echo "Extracting Rodent III package..."
            extract_verified "$RODENT3_TMP" "${RODENT3_SHA256}" "$ENGINES_DIR/rodent3" || {
                echo "Extraction failed for Rodent III package." 1>&2
                rm -f "$RODENT3_TMP"
                exit 1
            }
            rm -f "$RODENT3_TMP"

            echo "Rodent III package installed successfully."
        else
            echo "Rodent III files already present."
        fi

        if [ ! -d "$ENGINES_DIR/rodent4" ]; then
            echo "No Rodent IV files found. Installing package..."

            RODENT4_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/x86_64_rodent4_large.tar.gz"
            RODENT4_SHA256="7ad323312ea8322d9e1006fe0cb4fce3e6cc0624f8371ac6d2519c2c1bba506e"
            RODENT4_TMP="$TMP_DIR/x86_64_rodent4_large.tar.gz"

            echo "Downloading Rodent IV package..."
            if command -v curl >/dev/null 2>&1; then
                curl -L -o "$RODENT4_TMP" "$RODENT4_URL" || exit 1
            elif command -v wget >/dev/null 2>&1; then
                wget -O "$RODENT4_TMP" "$RODENT4_URL" || exit 1
            else
                echo "Error: need curl or wget to download" 1>&2
                exit 1
            fi

            echo "Extracting Rodent IV package..."
            extract_verified "$RODENT4_TMP" "${RODENT4_SHA256}" "$ENGINES_DIR/rodent4" || {
                echo "Extraction failed for Rodent IV package." 1>&2
                rm -f "$RODENT4_TMP"
                exit 1
            }
            rm -f "$RODENT4_TMP"

            echo "Rodent IV package installed successfully."
        else
            echo "Rodent IV files already present."
        fi
    else
        echo "Skipping Rodent III and IV packages for small variant."
    fi
fi

# --- Common LC0 weights ------------------------------------------------------
if [ ! -d "$ENGINES_DIR/lc0_weights" ]; then
    echo "Installing LC0 weights..."

    WEIGHTS_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/lc0_weights.tar.gz"
    WEIGHTS_SHA256="6b4d6b0c23fdd8f3e955a639b597aaefa403452b692ce012c03145b35f84e66f"
    TMPFILE="$TMP_DIR/lc0_weights.tar.gz"

    echo "Downloading LC0 weights..."
    if command -v curl >/dev/null 2>&1; then
        curl -L -o "$TMPFILE" "$WEIGHTS_URL" || exit 1
    elif command -v wget >/dev/null 2>&1; then
        wget -O "$TMPFILE" "$WEIGHTS_URL" || exit 1
    else
        echo "Error: need curl or wget to download" 1>&2
        exit 1
    fi

    echo "Extracting LC0 weights..."
    extract_verified "$TMPFILE" "${WEIGHTS_SHA256}" "$ENGINES_DIR/lc0_weights" || {
        extract_status=$?
        echo "Extraction failed for LC0 weights." 1>&2
        [ "$extract_status" -eq 1 ] && sh "$RESTORE_SCRIPT" lc0
        rm -f "$TMPFILE"
        exit 1
    }
    rm -f "$TMPFILE"

    echo "LC0 weights installed successfully."
else
    echo "LC0 weights already present in engines folder."
fi

# --- Script engines ----------------------------------------------------------
if [ ! -d "$ENGINES_DIR/script_engines" ]; then
    echo "Installing script engines..."

    SCRIPTS_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/script_engines.tar.gz"
    SCRIPTS_SHA256="a9fecd3933b8a2b2d3d19ecfdce6fce46004eda094b210d6777dcce60116a2d0"
    TMPFILE="$TMP_DIR/script_engines.tar.gz"

    echo "Downloading script engines..."
    if command -v curl >/dev/null 2>&1; then
        curl -L -o "$TMPFILE" "$SCRIPTS_URL" || exit 1
    elif command -v wget >/dev/null 2>&1; then
        wget -O "$TMPFILE" "$SCRIPTS_URL" || exit 1
    else
        echo "Error: need curl or wget to download" 1>&2
        exit 1
    fi

    echo "Extracting script engines..."
    extract_verified "$TMPFILE" "${SCRIPTS_SHA256}" "$ENGINES_DIR/script_engines" || {
        echo "Extraction failed for script engines." 1>&2
        rm -f "$TMPFILE"
        exit 1
    }
    rm -f "$TMPFILE"

    echo "Script engines installed successfully."
else
    echo "Script engines already present in engines folder."
fi

# --- pgn_audio files ---------------------------------------------------
if [ "$ENGINE_VARIANT" = "large" ]; then
    if [ ! -d "$ENGINES_DIR/pgn_engine/pgn_audio" ]; then
        echo "Installing pgn_audio files..."

        AUDIO_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/pgn_audio.tar.gz"
        AUDIO_SHA256="500218e07a3f4c6587ae2b35858ac66fac79f50ecaeaf074b8bf68cba0ee3462"
        TMPFILE="$TMP_DIR/pgn_audio.tar.gz"

        echo "Downloading pgn_audio files..."
        if command -v curl >/dev/null 2>&1; then
            curl -L -o "$TMPFILE" "$AUDIO_URL" || exit 1
        elif command -v wget >/dev/null 2>&1; then
            wget -O "$TMPFILE" "$AUDIO_URL" || exit 1
        else
            echo "Error: need curl or wget to download" 1>&2
            exit 1
        fi

        echo "Extracting pgn_audio files..."
        extract_verified "$TMPFILE" "${AUDIO_SHA256}" "$ENGINES_DIR/pgn_engine/pgn_audio" || { rm -f "$TMPFILE"; exit 1; }
        rm -f "$TMPFILE"

        echo "pgn_audio files installed successfully."
    else
        echo "pgn_audio files already present in engines folder."
    fi
else
    echo "Skipping pgn_audio files for small variant."
fi

exit 0
