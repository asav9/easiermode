#!/bin/bash
# Installs Miniforge (conda) for you when conda is missing. Used by easy_install.sh and bootstrap.sh; can be run alone.
#
#   bash <repo>/scripts/install_miniforge.sh            # dry-run: shows what it would do, changes nothing
#   bash <repo>/scripts/install_miniforge.sh --apply    # downloads, checks the checksum, installs
#
# Options:
#   --dir <folder>   where conda goes (default: $MINIFORGE_DIR or ~/miniforge3; about 1 GB)
#   --no-init        do not add the conda block to ~/.bashrc (default: it is added, like the Miniforge installer does)
#
# Safe to run again: an existing install in <folder> is kept. Needs curl or wget and internet.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

APPLY=0; INIT=1; DIR="${MINIFORGE_DIR:-$HOME/miniforge3}"
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --dir) DIR="$2"; shift ;;
    --no-init) INIT=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see: bash $0 --help)"; exit 2 ;;
  esac
  shift
done
DIR="$(readlink -m "$DIR")"

OS="$(uname -s)"; ARCH="$(uname -m)"
case "$OS" in Linux) OSN=Linux ;; Darwin) OSN=MacOSX ;; *) echo "STOP: no Miniforge for $OS"; exit 1 ;; esac
FILE="Miniforge3-$OSN-$ARCH.sh"
BASE=https://github.com/conda-forge/miniforge/releases/latest/download

echo "== Miniforge (conda)"
echo "   folder : $DIR"
echo "   file   : $FILE (from $BASE)"
if [ -x "$DIR/bin/conda" ]; then
  echo "   state  : installed already; kept"
  echo "RESULT: already installed"
  exit 0
fi
if [ -e "$DIR" ] && { [ ! -d "$DIR" ] || [ -n "$(ls -A "$DIR" 2>/dev/null)" ]; }; then
  echo "STOP: $DIR exists, is not empty and has no conda. Give another folder with --dir, or remove it."
  exit 1
fi
if command -v curl >/dev/null 2>&1; then GET() { curl -fsSL --retry 3 -o "$2" "$1"; }
elif command -v wget >/dev/null 2>&1; then GET() { wget -q -O "$2" "$1"; }
else echo "STOP: neither curl nor wget is available, so Miniforge cannot be downloaded."; exit 1; fi
PARENT="$(dirname "$DIR")"
while [ ! -d "$PARENT" ]; do PARENT="$(dirname "$PARENT")"; done
[ -w "$PARENT" ] || { echo "STOP: cannot write in $PARENT"; exit 1; }
echo "   free disk there: $(df -BG --output=avail "$PARENT" 2>/dev/null | tail -1 | tr -d ' ') (needs about 1 GB)"
echo "   plan   : download, check the sha256 checksum, install into $DIR$([ $INIT = 1 ] && echo ", add conda to ~/.bashrc")"

if [ $APPLY = 0 ]; then
  echo
  echo "RESULT: dry-run. Nothing was changed. Run the same with --apply to install."
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "   downloading ..."
GET "$BASE/$FILE" "$TMP/$FILE"
GET "$BASE/$FILE.sha256" "$TMP/$FILE.sha256"
want="$(awk '{print $1}' "$TMP/$FILE.sha256")"
if command -v sha256sum >/dev/null 2>&1; then got="$(sha256sum "$TMP/$FILE" | awk '{print $1}')"
else got="$(shasum -a 256 "$TMP/$FILE" | awk '{print $1}')"; fi
if [ -z "$want" ] || [ "$want" != "$got" ]; then
  echo "STOP: the checksum of the download does not match (wanted $want, got $got). Nothing was installed."
  exit 1
fi
echo "   checksum OK; installing ..."
bash "$TMP/$FILE" -b -p "$DIR"
if [ $INIT = 1 ]; then
  "$DIR/bin/conda" init bash >/dev/null 2>&1 || echo "   WARN: 'conda init bash' failed; run: source $DIR/etc/profile.d/conda.sh"
  "$DIR/bin/conda" config --set auto_activate_base false >/dev/null 2>&1 || true
fi
echo "   done   : $("$DIR/bin/conda" --version)"
echo "RESULT: installed $DIR"
