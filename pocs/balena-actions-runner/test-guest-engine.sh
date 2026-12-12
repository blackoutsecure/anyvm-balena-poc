#!/bin/sh
# shellcheck disable=SC2016
set -eu

image="${1:?Usage: test-guest-engine.sh IMAGE first|second|failure-probe}"
phase="${2:?Usage: test-guest-engine.sh IMAGE first|second|failure-probe}"
expected_version="${3:-9.1.2}"
results=/mnt/data/cloud-smoke-results.tsv
marker=cloud-smoke-persistent-data

run_case() {
    case_name="$1"
    shift
    case_start="$(date +%s)"
    case_status=0
    "$@" || case_status=$?
    case_elapsed="$(($(date +%s) - case_start))"
    if [ "$case_status" -ne 0 ]; then
        printf '%s\tfail\t%s\n' "$case_name" "$case_elapsed" >> "$results"
        printf 'FAIL: %s (exit %s)\n' "$case_name" "$case_status" >&2
        exit "$case_status"
    fi
    printf '%s\tpass\t%s\n' "$case_name" "$case_elapsed" >> "$results"
    printf 'PASS: %s (%ss)\n' "$case_name" "$case_elapsed"
}

host_identity() {
    test "$(uname -m)" = x86_64 || return 1
    grep -qx 'ID="balena-os"' /etc/os-release || return 1
    grep -Fxq "VERSION_ID=\"$expected_version\"" /etc/os-release || return 1
    systemctl is-active --quiet balena.service || return 1
    systemctl is-active --quiet balena-supervisor.service || return 1
    test "$(balena-engine inspect --format '{{.State.Running}}' balena_supervisor)" = true
}

container_lifecycle() {
    balena-engine create --name cloud-smoke-lifecycle "$image" \
        node -e 'console.log("cloud-smoke-output")' || return 1
    balena-engine start --attach cloud-smoke-lifecycle || return 1
    test "$(balena-engine inspect --format '{{.State.ExitCode}}' cloud-smoke-lifecycle)" = 0 || return 1
    balena-engine logs cloud-smoke-lifecycle | grep -qx cloud-smoke-output || return 1
    balena-engine rm cloud-smoke-lifecycle || return 1
    test -z "$(balena-engine ps --all --quiet --filter name=cloud-smoke-lifecycle)"
}

container_failure() {
    status=0
    balena-engine run --name cloud-smoke-failure "$image" \
        sh -c 'echo expected-container-failure >&2; exit 42' || status=$?
    test "$status" -eq 42 || return 1
    test "$(balena-engine inspect --format '{{.State.ExitCode}}' cloud-smoke-failure)" = 42 || return 1
    balena-engine logs cloud-smoke-failure 2>&1 | grep -qx expected-container-failure || return 1
    balena-engine rm cloud-smoke-failure
}

volume_recreation() {
    balena-engine volume create cloud-smoke-volume || return 1
    balena-engine run --rm -v cloud-smoke-volume:/data "$image" \
        sh -c 'printf "%s\n" "$1" > /data/marker' sh "$marker" || return 1
    balena-engine run --rm -v cloud-smoke-volume:/data:ro "$image" \
        sh -c 'test "$(cat /data/marker)" = "$1"' sh "$marker"
}

start_service() {
    balena-engine network create cloud-smoke-network || return 1
    balena-engine run --detach --name cloud-smoke-service --restart always \
        --network cloud-smoke-network --user 10001:10001 --cap-drop ALL \
        --security-opt no-new-privileges:true -v cloud-smoke-volume:/data:ro \
        "$image" node -e '
          const fs = require("node:fs");
          require("node:http").createServer((req, res) => {
            res.end(fs.readFileSync("/data/marker", "utf8"));
          }).listen(8080, "0.0.0.0");
        '
}

service_network() {
    balena-engine run --rm --network cloud-smoke-network "$image" node -e '
      (async () => {
        const response = await fetch("http://cloud-smoke-service:8080", {
          signal: AbortSignal.timeout(20000)
        });
        if (!response.ok || (await response.text()).trim() !== "cloud-smoke-persistent-data") {
          throw new Error("Unexpected bridge-network service response");
        }
      })().catch(error => { console.error(error); process.exitCode = 1; });
    '
}

restart_persistence() {
    old_boot="$(cat /mnt/data/cloud-smoke-boot-id)" || return 1
    test "$(cat /proc/sys/kernel/random/boot_id)" != "$old_boot" || return 1
    balena-engine run --rm -v cloud-smoke-volume:/data:ro "$image" \
        sh -c 'test "$(cat /data/marker)" = "$1"' sh "$marker" || return 1
    for _ in $(seq 1 60); do
        if [ "$(balena-engine inspect --format '{{.State.Running}}' cloud-smoke-service)" = true ]; then
            if service_network; then
                return 0
            fi
        fi
        sleep 1
    done
    echo "Persistent container did not restart within 60 seconds" >&2
    return 1
}

engine_restart() {
    systemctl restart balena.service || return 1
    for _ in $(seq 1 60); do
        if balena-engine info >/dev/null 2>&1 &&
            [ "$(balena-engine inspect --format '{{.State.Running}}' cloud-smoke-service)" = true ]; then
            if service_network; then
                return 0
            fi
        fi
        sleep 1
    done
    echo "Engine/service did not recover within 60 seconds" >&2
    return 1
}

remove_resources() {
    balena-engine rm --force cloud-smoke-service || return 1
    balena-engine network rm cloud-smoke-network || return 1
    balena-engine volume rm cloud-smoke-volume || return 1
    test -z "$(balena-engine ps --all --quiet --filter name=cloud-smoke-)" || return 1
    test -z "$(balena-engine network ls --quiet --filter name=cloud-smoke-network)" || return 1
    test -z "$(balena-engine volume ls --quiet --filter name=cloud-smoke-volume)"
}

case "$phase" in
    first)
        : > "$results"
        run_case host-and-supervisor-readiness host_identity
        run_case container-create-start-logs-remove container_lifecycle
        run_case container-nonzero-exit container_failure
        run_case container-nonroot-socket-free balena-engine run --rm \
            --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges:true \
            "$image" node -e '
              const fs = require("node:fs");
              if (process.getuid() !== 10001 ||
                  fs.existsSync("/var/run/docker.sock") ||
                  fs.existsSync("/var/run/balena-engine.sock")) {
                throw new Error("Unexpected container identity or engine socket");
              }
            '
        run_case container-dns-https-egress balena-engine run --rm "$image" node -e '
          (async () => {
            const response = await fetch("https://registry.npmjs.org/-/ping", {
              signal: AbortSignal.timeout(20000)
            });
            if (!response.ok) throw new Error(`HTTPS egress returned ${response.status}`);
          })().catch(error => { console.error(error); process.exitCode = 1; });
        '
        run_case volume-survives-container-recreation volume_recreation
        run_case persistent-service-start start_service
        run_case bridge-dns-service-connectivity service_network
        run_case engine-restart-service-recovery engine_restart
        cat /proc/sys/kernel/random/boot_id > /mnt/data/cloud-smoke-boot-id
        ;;
    second)
        run_case second-boot-host-readiness host_identity
        run_case reboot-volume-service-persistence restart_persistence
        run_case guest-resource-cleanup remove_resources
        ;;
    failure-probe)
        results=/mnt/data/cloud-smoke-expected-failure.tsv
        : > "$results"
        run_case intentional-failure sh -c 'exit 42'
        ;;
    *)
        echo "Unsupported guest test phase: $phase" >&2
        exit 2
        ;;
esac
