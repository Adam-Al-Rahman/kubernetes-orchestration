#!/usr/bin/env bash
# Download klab, check it, and install it for this user. Run by `task machine`.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
# shellcheck source=scripts/packages.sh
. scripts/packages.sh
VERSION="${1:?version}"
case "$(uname -m)" in
  x86_64) sum=f92b1400e680e9984d2f8b03a62a4d299eb012aa78e449b94eaefe2f7206b85e ;;
  aarch64) sum=fe9a4212aa1f37161e210866140e6b8613b1dbca75f7c9513599d159f2f463c4 ;;
  *) fail "Only x86_64 and aarch64 machines are supported." ;;
esac
temporary="$(mktemp -d)"
trap 'rm -rf "$temporary"' EXIT
download "https://github.com/Adam-Al-Rahman/klab/releases/download/v$VERSION/klab-linux-$(uname -m)" "$sum" "$temporary/klab"
install -D -m 755 "$temporary/klab" "$HOME/.local/bin/klab"
echo "klab $VERSION: installed"
