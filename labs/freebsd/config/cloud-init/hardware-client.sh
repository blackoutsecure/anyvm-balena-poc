#!/bin/sh
set -eu

directory=/usr/local/etc/freebsd-poc/hardware
endpoint="${1:-metadata}"
case "$endpoint" in
  metadata|stream) ;;
  *) printf 'ERROR: use metadata or stream\n' >&2; exit 64 ;;
esac
for name in url ca.pem client.crt client.key; do
  [ -s "$directory/$name" ] || {
    printf 'ERROR: hardware client is not provisioned: missing %s\n' "$name" >&2
    exit 78
  }
done
url=$(cat "$directory/url")
case "$url" in
  https://*) ;;
  *) printf 'ERROR: hardware URL must use HTTPS\n' >&2; exit 64 ;;
esac
case "$url" in
  *[\?\#@\ ]*) printf 'ERROR: hardware URL cannot contain credentials, query or fragment\n' >&2; exit 64 ;;
esac
exec env -i PATH=/usr/bin:/bin \
  SSL_CA_CERT_FILE="$directory/ca.pem" \
  SSL_CLIENT_CERT_FILE="$directory/client.crt" \
  SSL_CLIENT_KEY_FILE="$directory/client.key" \
  SSL_NO_TLS1=1 SSL_NO_TLS1_1=1 \
  /usr/bin/fetch -q -T 10 -o - "${url%/}/v1/$endpoint"
