# deco-exporter — Prometheus exporter for per-client traffic on a TP-Link Deco
# mesh, read from the main Deco's local admin API (homelab#1931).
#
# Dependencies install from a fully hashed lock (requirements.txt), wheels
# only. `--only-binary :all:` matters: the lock also carries the sdist hash
# uv emits for tplinkrouterc6u, and refusing sdists means the only artifact
# pip can accept is the vetted wheel (homelab#1931, sha256 c0e5a496…).
# OS packages: upgraded from a pinned Debian snapshot (homelab#3053, D-051).
# python:3.15-slim is a moving tag that upstream republishes on its own
# schedule. Without an upgrade, a rebuild re-ships whatever Debian packages it
# had: on 2026-12-16 this image carried 56 fixable OS CVEs that no rebuild
# could remove. The upgrade reads a snapshot, not the live mirror, the same
# way as kroger-mcp-docker (design: dvystrcil/homelab
# architecture/apt-snapshot-image-builds.md):
#   - APT_SNAPSHOT is written once, here. The weekly bump job
#     (homelab bin/bump-apt-snapshot.py) finds this line and moves it.
#   - APT_SNAPSHOT_BASE is the `debian` repo URL, without the ID. It must stay
#     exactly https://snapshot.debian.org/archive/debian (the bump job probes
#     it). In-cluster CI passes the apt-cacher-ng form, so a cache outage fails
#     the build; nothing falls back to the live mirror.
#   - Check-Valid-Until: no on both stanzas: trixie-security's InRelease
#     expires after 7 days, and a snapshot is old data on purpose. apt still
#     checks every index against Debian's archive key.
#   - Build time only: the RUN backs up debian.sources, pins it, upgrades, then
#     puts the original back and clears the lists, in one layer.
#   - tests/apt-snapshot-test.sh proves it builds with the live mirror blocked,
#     fails clearly with the snapshot source blocked, and that the final image's
#     apt sources name neither the snapshot nor the cache.
ARG APT_SNAPSHOT=20261228T140000Z
ARG APT_SNAPSHOT_BASE=https://snapshot.debian.org/archive/debian

FROM python:3.15-slim
ARG APT_SNAPSHOT
ARG APT_SNAPSHOT_BASE

# Point apt at the snapshot, refuse to go on if any live-mirror source is left,
# upgrade, then restore the stock sources. The base must end in /debian:
# debian-security is derived from it.
RUN archive="${APT_SNAPSHOT_BASE%/debian}" && \
    test "${archive}/debian" = "${APT_SNAPSHOT_BASE}" && \
    cp -p /etc/apt/sources.list.d/debian.sources /tmp/debian.sources.orig && \
    sed -i -E \
      -e "s|^URIs: http://deb\.debian\.org/debian-security/?$|URIs: ${archive}/debian-security/${APT_SNAPSHOT}/\nCheck-Valid-Until: no|" \
      -e "s|^URIs: http://deb\.debian\.org/debian/?$|URIs: ${archive}/debian/${APT_SNAPSHOT}/\nCheck-Valid-Until: no|" \
      /etc/apt/sources.list.d/debian.sources && \
    test "$(grep -c "^URIs: ${archive}/debian\(-security\)\?/${APT_SNAPSHOT}/$" /etc/apt/sources.list.d/debian.sources)" -eq 2 && \
    ! grep -rsE '^ *(deb |URIs:).*(deb|security)\.debian\.org' /etc/apt/sources.list /etc/apt/sources.list.d/ && \
    apt-get update --error-on=any -o Acquire::Retries=3 && \
    DEBIAN_FRONTEND=noninteractive apt-get upgrade -y && \
    mv /tmp/debian.sources.orig /etc/apt/sources.list.d/debian.sources && \
    rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN python3 -m pip install --no-cache-dir --require-hashes --only-binary :all: \
        -r /app/requirements.txt && \
    # pip is build-time only; its vendored packages carry CVEs (homelab#1697).
    python3 -m pip uninstall -y pip

COPY src/ /app/src/

# Same uid the Deployment runs as; nothing is written at runtime, so the pod
# can use readOnlyRootFilesystem without even a /tmp mount.
USER 1000:1000

EXPOSE 9850

ENTRYPOINT ["python3", "-m", "deco_exporter.main"]
