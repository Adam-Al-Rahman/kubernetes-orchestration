#!/usr/bin/env bash
set -euo pipefail

VERSION="0.41.2"
ARCHIVE="kubeseal-${VERSION}-linux-amd64.tar.gz"
EXPECTED_SHA256="666b5db6788ad1dedb56e2d97064e1cc3779aa77bbd6f4b56b62beeb1941ed79"
DEST="${HOME}/.local/bin"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

case "$(uname -m)" in
  x86_64) ;;
  *) echo "This pinned installer currently supports Linux x86_64 only." >&2; exit 1 ;;
esac

command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }
command -v sha256sum >/dev/null || { echo "sha256sum is required" >&2; exit 1; }

URL="https://github.com/bitnami/sealed-secrets/releases/download/v${VERSION}/${ARCHIVE}"
curl --fail --location --silent --show-error "$URL" -o "$TMP/$ARCHIVE"
echo "${EXPECTED_SHA256}  $TMP/$ARCHIVE" | sha256sum --check --status || {
  echo "kubeseal archive checksum mismatch" >&2
  exit 1
}

tar -xzf "$TMP/$ARCHIVE" -C "$TMP" kubeseal
mkdir -p "$DEST"
install -m 0755 "$TMP/kubeseal" "$DEST/kubeseal"
echo "Installed kubeseal ${VERSION} at $DEST/kubeseal"
echo "Ensure $DEST is on PATH."
