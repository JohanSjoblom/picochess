#!/bin/sh
# install-books-games.sh – Download and install opening books and game resources
# POSIX-compliant; intended to run as user pi (no sudo).
# Draft version with placeholder asset URLs for release v4.2.0.
#

REPO_DIR=${REPO_DIR:-/opt/picochess}
TMP_DIR="${HOME}/pico_backups/current/tmp"

if [ ! -d "$REPO_DIR" ]; then
    echo "Repository directory $REPO_DIR not found. Aborting." >&2
    exit 1
fi

mkdir -p "$TMP_DIR" || exit 1

BOOKS_ARCHIVE="books.tar.gz"
GAMES_ARCHIVE="gamesdb.tar.gz"
OPENINGDATA_ARCHIVE="openingdata.tar.gz"
BOOKS_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/${BOOKS_ARCHIVE}"
BOOKS_SHA256="9180e22fe93ef23e6538410584fd49ca098b885c2bf8e4aec1bd11ca95268778"
GAMES_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/${GAMES_ARCHIVE}"
GAMES_SHA256="7bac6a0bf402dd1c23e7da8ddf8a19f3391a6be607470280671818e88c350c79"
OPENINGDATA_URL="https://github.com/JohanSjoblom/picochess/releases/download/v4.2.0/${OPENINGDATA_ARCHIVE}"
OPENINGDATA_SHA256="498fc77d8aba7e56992f798cfc8cc375fe7f5b42d19634d7c77d8e38cbde891e"
BOOKS_TMP="$TMP_DIR/$BOOKS_ARCHIVE"
GAMES_TMP="$TMP_DIR/$GAMES_ARCHIVE"
OPENINGDATA_TMP="$TMP_DIR/$OPENINGDATA_ARCHIVE"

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

download_asset() {
    URL=$1
    DEST=$2
    if command -v curl >/dev/null 2>&1; then
        curl -L -o "$DEST" "$URL" || return 1
    elif command -v wget >/dev/null 2>&1; then
        wget -O "$DEST" "$URL" || return 1
    else
        echo "Error: need curl or wget to download assets." >&2
        return 1
    fi
    if ! verify_sha256 "$DEST" "$3"; then
        rm -f "$DEST"
        return 1
    fi
    return 0
}

extract_asset() {
    TARFILE=$1
    TARGET_DIR=$2
    if ! tar -xzf "$TARFILE" -C "$TARGET_DIR"; then
        echo "Extraction failed for $TARFILE" >&2
        rm -f "$TARFILE"
        return 1
    fi
    rm -f "$TARFILE"
    return 0
}

if [ -d "$REPO_DIR/books" ]; then
    echo "Books directory already exists - skipping download."
else
    echo "Downloading opening books archive..."
    download_asset "$BOOKS_URL" "$BOOKS_TMP" "$BOOKS_SHA256" || exit 1
    echo "Extracting opening books into $REPO_DIR/books..."
    mkdir -p "$REPO_DIR/books" || exit 1
    extract_asset "$BOOKS_TMP" "$REPO_DIR/books" || exit 1
fi

if [ -d "$REPO_DIR/gamesdb" ]; then
    echo "Gamesdb directory already exists - skipping download."
else
    echo "Downloading games archive..."
    download_asset "$GAMES_URL" "$GAMES_TMP" "$GAMES_SHA256" || exit 1
    echo "Extracting games into $REPO_DIR/gamesdb..."
    mkdir -p "$REPO_DIR/gamesdb" || exit 1
    extract_asset "$GAMES_TMP" "$REPO_DIR/gamesdb" || exit 1
fi

OPENINGDATA_FILE="$REPO_DIR/obooksrv/opening.data"
if [ -f "$OPENINGDATA_FILE" ]; then
    echo "Opening data already exists - skipping download."
else
    echo "Downloading opening data archive..."
    download_asset "$OPENINGDATA_URL" "$OPENINGDATA_TMP" "$OPENINGDATA_SHA256" || exit 1
    echo "Extracting opening data into $REPO_DIR/obooksrv..."
    mkdir -p "$REPO_DIR/obooksrv" || exit 1
    extract_asset "$OPENINGDATA_TMP" "$REPO_DIR/obooksrv" || exit 1
fi

# Ensure correct tcscid binary is selected for this architecture
if [ -d "$REPO_DIR/gamesdb" ]; then
    ARCH=$(uname -m)
    TCSCID_SRC="$REPO_DIR/gamesdb/$ARCH/tcscid"
    TCSCID_LINK="$REPO_DIR/gamesdb/tcscid"
    if [ -f "$TCSCID_SRC" ]; then
        ln -sf "$TCSCID_SRC" "$TCSCID_LINK"
    else
        echo "Warning: tcscid binary for arch '$ARCH' not found in gamesdb." >&2
    fi
fi

# Ensure resulting directories are owned by pi
chown -R pi:pi "$REPO_DIR/books" 2>/dev/null || true
chown -R pi:pi "$REPO_DIR/gamesdb" 2>/dev/null || true
chown -R pi:pi "$REPO_DIR/obooksrv" 2>/dev/null || true

echo "Book and game resources installed."
exit 0
