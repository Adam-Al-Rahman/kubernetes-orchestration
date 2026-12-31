# Used by ./up and machine.sh: install packages and check downloads.
# shellcheck shell=bash
fail() { printf '%s\n' "$@" >&2; exit 1; }

install_packages() { # one name for each family: apt, dnf, zypper, pacman
  local apt="$1" dnf="${2:-}" zypper="${3:-}" pacman="${4:-}"
  if command -v apt-get >/dev/null; then
    sudo apt-get update -q >/dev/null && sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "$apt" >/dev/null
  elif command -v dnf >/dev/null; then sudo dnf install -y -q "$dnf"
  elif command -v zypper >/dev/null; then sudo zypper --non-interactive --quiet install "$zypper"
  elif command -v pacman >/dev/null; then sudo pacman -S --needed --noconfirm "$pacman" # no partial upgrades on Arch
  else fail "No supported package manager found (apt, dnf, zypper or pacman)."; fi
}

need() { # COMMAND PACKAGE...; one package name when all families agree
  command -v "$1" >/dev/null || PATH="$PATH:/usr/sbin:/sbin" command -v "$1" >/dev/null || {
    echo "installing $2"
    install_packages "$2" "${3:-$2}" "${4:-$2}" "${5:-$2}"
  }
}

download() { # URL SHA256 FILE
  curl -fsSL --retry 5 -o "$3" "$1"
  echo "$2  $3" | sha256sum --check --status || fail "The download $1 is not what was expected; nothing was installed."
}
