# Bumperline in a container.
#
#   docker compose up -d            (see docker-compose.yml), or:
#   docker run -d --name bumperline --network host -v bumperline-data:/data -e TZ=America/Chicago ghcr.io/d3isui/bumperline
#
# Everything that must survive the container being replaced lives in the /data volume: settings, channels, logos,
# backups, the TV app you've built (/data/tvapp), its signing key (/data/keys) and the build tools (/data/tools).
# Build arguments:
#   WITH_JDK=0   leave out Java (about 250 MB smaller, but this server then can't build the Android TV app)
FROM python:3.12-slim-bookworm

ARG WITH_JDK=1

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH \
    HOME=/data/home \
    TZ=Etc/UTC \
    BUMPERLINE_DOCKER=1 \
    BUMPERLINE_DATA=/data \
    BUMPERLINE_PORT=8420 \
    BUMPERLINE_TOOLS=/data/tools \
    BUMPERLINE_KEYS=/data/keys

# ffmpeg (with VAAPI / Quick Sync / NVENC support: pass the GPU through to use them), tini (a tiny init: forwards
# stop signals and reaps finished ffmpeg processes), time zones, and Java for building the TV app
RUN set -eux; \
    apt-get update; \
    pkgs="ffmpeg tini tzdata ca-certificates"; \
    if [ "$WITH_JDK" = "1" ]; then mkdir -p /usr/share/man/man1; pkgs="$pkgs openjdk-17-jdk-headless"; fi; \
    case "$(dpkg --print-architecture)" in \
      amd64) pkgs="$pkgs mesa-va-drivers intel-media-va-driver" ;; \
      arm64) pkgs="$pkgs mesa-va-drivers" ;; \
    esac; \
    apt-get install -y --no-install-recommends $pkgs; \
    rm -rf /var/lib/apt/lists/*

# Python packages in their own environment. "Update YouTube support" upgrades yt-dlp in here while the server runs
# (that lasts until the container is replaced; a newer image brings newer ones). A package without a build for this
# processor is skipped, like start.sh does: the server runs without the feature that needs it.
COPY requirements.txt /app/requirements.txt
RUN set -eux; \
    python -m venv /opt/venv; \
    if ! pip install -r /app/requirements.txt; then \
      grep -v '^[[:space:]]*#' /app/requirements.txt | while read -r pkg; do \
        [ -n "$pkg" ] && { pip install "$pkg" || echo "skipped $pkg"; }; \
      done; \
    fi

COPY . /app
WORKDIR /app

# The built TV app goes to the data volume (web/app is a link to /data/tvapp). The app, its Python environment and
# the data folder are writable by any user, so the container can run as whichever user owns your data folder.
RUN set -eux; \
    mv web/app web/app.dist; \
    ln -s /data/tvapp web/app; \
    chmod +x scripts/docker-entrypoint.sh; \
    useradd --uid 1000 --create-home --home-dir /home/bumperline bumperline; \
    mkdir -p /data; \
    chown bumperline:bumperline /data; \
    chmod -R a+rwX /app /opt/venv /data

USER bumperline
VOLUME /data
EXPOSE 8420

HEALTHCHECK --interval=60s --timeout=10s --start-period=90s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/tvapp/hello' % os.environ.get('BUMPERLINE_PORT', '8420'), timeout=8)" || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/scripts/docker-entrypoint.sh"]
CMD ["python", "broadcast.py"]
