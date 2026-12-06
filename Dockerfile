# PicoChess with board-type = noeboard for local manual and MCP testing.
# Builds for linux/arm64 (aarch64) and linux/amd64 (x86_64); see docker-testing.md.
# The image holds Python packages, engines and books. The code comes from the
# mounted checkout at every start (docker/entrypoint.sh).
FROM python:3.13-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-dev libportaudio2 libsndfile1 rsync sox \
    && rm -rf /var/lib/apt/lists/*

# Test-only login. The host browser and MCP server are remote clients for
# PicoChess, so settings changes ask for a system login, as on a Pi.
RUN useradd -m pi && echo 'pi:picochess' | chpasswd

WORKDIR /opt/picochess
ENV PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# uname -m reports the target architecture under buildx, so the installers pick
# engines-aarch64-small or engines-x86_64-small themselves.
COPY install-engines.sh restore-engines-from-backup.sh install-books-games.sh ./
RUN REPO_DIR=/opt/picochess sh install-engines.sh small \
    && REPO_DIR=/opt/picochess sh install-books-games.sh \
    && rm -rf /root/pico_backups

COPY docker/entrypoint.sh /usr/local/bin/picochess-entrypoint
ENV SDL_AUDIODRIVER=dummy PYTHONUNBUFFERED=1
EXPOSE 80
ENTRYPOINT ["picochess-entrypoint"]
