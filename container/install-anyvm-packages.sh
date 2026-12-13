#!/bin/sh
set -eu

qemu='1:10.0.13+ds-0+deb13u1'
firmware='2025.02-8+deb13u1'
sources=/etc/apt/sources.list.d/debian.sources
export DEBIAN_FRONTEND=noninteractive

fail() {
    echo "AnyVM package policy: $*" >&2
    exit 1
}

apt() {
    apt-get -o APT::Update::Error-Mode=any \
        -o Acquire::Retries=0 -o Acquire::http::AllowRedirect=false \
        -o Acquire::https::AllowRedirect=false "$@"
}

qemu_packages='qemu-system-arm qemu-system-common qemu-system-data qemu-utils'
firmware_packages='qemu-efi-aarch64'
case "$(dpkg --print-architecture)" in
    amd64)
        qemu_packages="$qemu_packages qemu-system-x86 qemu-system-ppc qemu-system-riscv"
        firmware_packages="$firmware_packages ovmf qemu-efi-riscv64"
        ;;
    arm64) ;;
    *) fail "expected an AMD64 or ARM64 container" ;;
esac

verify_packages() {
    source=$1 version=$2
    for package in $3; do
        installed=$(dpkg-query -W -f='${db:Status-Status} ${source:Package} ${source:Version}' "$package") \
            || fail "missing $package"
        [ "$installed" = "installed $source $version" ] \
            || fail "$package: expected installed $source $version, found '$installed'"
    done
}

verify_mirrors() {
    grep -q '^URIs: https://' "$sources" || fail "missing HTTPS Debian sources"
    if grep -q '^URIs: .*http://' "$sources"; then
        fail "HTTP Debian source remains configured"
    fi
}

apt_version=$(dpkg-query -W -f='${source:Version}' apt) || fail "missing APT"
dpkg --compare-versions "$apt_version" ge 3.0.4 || fail "APT 3.0.4 or newer is required"
verify_packages apt "$apt_version" 'apt libapt-pkg7.0'
dpkg --compare-versions "$qemu" ge '1:10.0.10+ds-0+deb13u1' \
    || fail "QEMU pin predates the Debian fix for CVE-2026-3886"

case "${1-}" in
    '')
        # Bootstrap the CA bundle from the signed Debian archive, then use HTTPS.
        apt update
        apt install -y --no-install-recommends ca-certificates
        sed -i 's|^URIs: http://|URIs: https://|' "$sources"
        verify_mirrors
        rm -r /var/lib/apt/lists
        apt update
        apt upgrade -y --no-install-recommends
        set -- python3 ipxe-qemu seabios zstd xz-utils
        for package in $qemu_packages; do set -- "$@" "$package=$qemu"; done
        for package in $firmware_packages; do set -- "$@" "$package=$firmware"; done
        apt install -y --no-install-recommends "$@"
        apt clean
        rm -r /var/lib/apt/lists
        ;;
    --check) ;;
    *)
        fail "usage: $0 [--check]"
        ;;
esac

verify_mirrors
verify_packages qemu "$qemu" "$qemu_packages"
verify_packages edk2 "$firmware" "$firmware_packages"
test -s /usr/share/qemu/efi-virtio.rom || fail "missing EFI virtio network ROM"
test -s /usr/share/seabios/vgabios-ramfb.bin || fail "missing ramfb VGA ROM"
