# PicoChess with board-type = noeboard for local manual and MCP testing.
# Builds for linux/arm64 (aarch64) and linux/amd64 (x86_64); see docker-testing.md.
# The image holds Python packages, engines and books. The code comes from the
# mounted checkout at every start (docker/entrypoint.sh).
# Trixie as on current Raspberry Pi OS: some packed engines need its glibc.
# --build-arg DEBIAN=bookworm checks Raspberry Pi OS Bookworm compatibility.
ARG DEBIAN=trixie
FROM python:3.13-${DEBIAN}

# libopenblas0 for Lc0; nodejs for the browser JavaScript unit tests.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-dev libopenblas0 libportaudio2 libsndfile1 nodejs rsync sox \
    && rm -rf /var/lib/apt/lists/*

# Test-only login. The host browser and MCP server are remote clients for
# PicoChess, so settings changes ask for a system login, as on a Pi.
RUN useradd -m pi && echo 'pi:picochess' | chpasswd

WORKDIR /opt/picochess
ENV PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt test-requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r test-requirements.txt

# uname -m reports the target architecture under buildx, so the installers pick
# engines-aarch64-small or engines-x86_64-small themselves.
COPY install-engines.sh restore-engines-from-backup.sh install-books-games.sh ./
RUN REPO_DIR=/opt/picochess sh install-engines.sh small \
    && REPO_DIR=/opt/picochess sh install-books-games.sh \
    && rm -rf /root/pico_backups

# The packed PGN Replay engine starts /opt/picochess/venv/bin/python3, as on a Pi install.
RUN mkdir -p venv/bin && ln -s /usr/local/bin/python3 venv/bin/python3

COPY docker/entrypoint.sh /usr/local/bin/picochess-entrypoint
ENV SDL_AUDIODRIVER=dummy PYTHONUNBUFFERED=1
EXPOSE 80
ENTRYPOINT ["picochess-entrypoint"]
