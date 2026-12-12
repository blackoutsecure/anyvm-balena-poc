ARG BASE_IMAGE_DIGEST=sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
FROM mirror.gcr.io/library/debian:bookworm-slim@${BASE_IMAGE_DIGEST} AS download

ARG TARGETARCH
ARG RUNNER_VERSION=2.338.2

RUN set -eu; \
    actual_arch="$(dpkg --print-architecture)"; \
    runner_target_arch="${TARGETARCH:-$actual_arch}"; \
    [ "$actual_arch" = "$runner_target_arch" ] || { echo "Base image and target architecture differ" >&2; exit 1; }; \
    case "$runner_target_arch" in \
      amd64) runner_arch=x64; runner_sha=baebf204307bac6193480852732f0aba2ae97b6c5597c244f4d5558390147c40 ;; \
      arm64) runner_arch=arm64; runner_sha=670adb2f268fe21dcbb58b3db0e0aa9d5b3bddfe2c651481336e561ff86de945 ;; \
      *) echo "Unsupported runner architecture: $runner_target_arch" >&2; exit 1 ;; \
    esac; \
    apt-get update; \
    apt-get install --yes --no-install-recommends ca-certificates curl; \
    rm -rf /var/lib/apt/lists/*; \
    mkdir -p /opt/actions-runner; \
    curl --fail --location --silent --show-error --retry 3 \
      "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-${runner_arch}-${RUNNER_VERSION}.tar.gz" \
      --output /tmp/actions-runner.tar.gz; \
    echo "${runner_sha}  /tmp/actions-runner.tar.gz" | sha256sum --check; \
    tar -xzf /tmp/actions-runner.tar.gz -C /opt/actions-runner; \
    rm /tmp/actions-runner.tar.gz; \
    rm -rf /opt/actions-runner/externals/node20_alpine \
      /opt/actions-runner/externals/node24_alpine

FROM mirror.gcr.io/library/debian:bookworm-slim@${BASE_IMAGE_DIGEST}

RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
      ca-certificates git gosu libicu72 libkrb5-3 liblttng-ust1 \
      libssl3 tini xz-utils zlib1g \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 runner \
    && useradd --system --uid 10001 --gid runner --create-home --shell /bin/bash runner \
    && mkdir -p /opt/actions-runner \
    && chown runner:runner /opt/actions-runner

WORKDIR /opt/actions-runner
COPY --from=download --chown=runner:runner /opt/actions-runner/ ./
COPY entrypoint.sh /usr/local/bin/balena-runner-entrypoint
RUN chmod 0755 /usr/local/bin/balena-runner-entrypoint

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/balena-runner-entrypoint"]
