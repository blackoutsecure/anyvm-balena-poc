ARG TARGETPLATFORM=linux/amd64
ARG TARGETARCH=amd64
ARG BASE_IMAGE_DIGEST=sha256:311f7a192fd9a92b165a86b32fa3aae9005b11849bfb1db2d4fd784559ee464f
FROM mirror.gcr.io/library/debian:bookworm-slim@${BASE_IMAGE_DIGEST}

ARG TARGETPLATFORM
ARG TARGETARCH
ARG BASE_IMAGE_DIGEST
ARG QEMU_PACKAGE_VERSION=1:7.2+dfsg-7+deb12u18+b3
ARG CURL_VERSION=7.88.1-10+deb12u15
ARG CA_CERTIFICATES_VERSION=20250419~deb12u2
ARG GENISOIMAGE_VERSION=9:1.1.11-3.4
ARG PYTHON_VERSION=3.11.2-1+b1
ARG TINI_VERSION=0.19.0-1+b3

ENV DEBIAN_FRONTEND=noninteractive \
    POC_CACHE_DIR=/data/cache \
    POC_RUN_DIR=/data/vm \
    POC_VM_ACCEL=auto \
    POC_REQUIRE_KVM=auto

RUN test "$(dpkg --print-architecture)" = "${TARGETARCH}" \
    && apt-get update \
    && apt-get install --yes --no-install-recommends \
      "ca-certificates=${CA_CERTIFICATES_VERSION}" \
      "curl=${CURL_VERSION}" \
      "genisoimage=${GENISOIMAGE_VERSION}" \
      "python3=${PYTHON_VERSION}" \
      "qemu-system-x86=${QEMU_PACKAGE_VERSION}" \
      "qemu-utils=${QEMU_PACKAGE_VERSION}" \
      "tini=${TINI_VERSION}" \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/freebsd-balena-poc

COPY labs/freebsd/config ./config
COPY labs/freebsd/scripts ./scripts
COPY labs/freebsd/container/entrypoint.sh ./container/entrypoint.sh
COPY scripts/qmp-command.py ./scripts/qmp-command.py
COPY scripts/lib/balena.py ./scripts/lib/balena.py

RUN chmod 0755 \
      ./container/entrypoint.sh \
      ./scripts/*.sh \
      ./scripts/qmp-command.py \
      ./config/cloud-init/user-data \
    && dpkg-query \
      --showformat='${Package}=${Version}\n' \
      --show > /opt/freebsd-balena-poc/installed-packages.txt

VOLUME ["/data"]

LABEL org.opencontainers.image.title="FreeBSD-on-balenaOS QEMU POC" \
      org.opencontainers.image.description="Official FreeBSD amd64 VM under QEMU in a balena service" \
      org.opencontainers.image.vendor="BlackOut Secure" \
      org.opencontainers.image.source="https://github.com/blackoutsecure/anyvm-balena-poc" \
      io.balena.device-type="generic-amd64"

HEALTHCHECK \
  --interval=30s \
  --timeout=10s \
  --start-period=1200s \
  --retries=5 \
  CMD ["/opt/freebsd-balena-poc/scripts/health-check.sh"]

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/opt/freebsd-balena-poc/container/entrypoint.sh"]
