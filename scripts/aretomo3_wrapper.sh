#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
# easiermode wrapper for AreTomo3 v2.2.2 (CUDA 12 build). Installed as <tools>/AreTomo3/AreTomo3 by install_tools.sh.
# Its libraries are bundled in ./lib. Only the GPU driver library (libcuda.so.1) comes from the machine; some
# clusters keep it outside the system library path (it is found only after a module load), so look for it.
HERE="$(dirname "$(readlink -f "$0")")"
have=0
{ ldconfig -p 2>/dev/null || /sbin/ldconfig -p 2>/dev/null; } | grep -q 'libcuda\.so\.1 ' && have=1
IFS=: read -ra P <<< "${LD_LIBRARY_PATH:-}"
for d in "${P[@]}"; do [ -n "$d" ] && [ -e "$d/libcuda.so.1" ] && have=1; done
DRV=""
if [ $have = 0 ]; then
  # EASIERMODE_CUDA_DRIVER_DIR first; then common driver folders (Bright cluster manager, NVIDIA containers, distros)
  for d in ${EASIERMODE_CUDA_DRIVER_DIR:-} /cm/local/apps/cuda/libs/current/lib64 /usr/lib64/nvidia \
           /usr/local/nvidia/lib64 /usr/lib64 /usr/lib/x86_64-linux-gnu; do
    if [ -e "$d/libcuda.so.1" ]; then DRV="$d"; break; fi
  done
  [ -z "$DRV" ] && echo "easiermode AreTomo3 wrapper: libcuda.so.1 (GPU driver) not found; on a GPU node set" \
                        "EASIERMODE_CUDA_DRIVER_DIR to the folder that has it" >&2
fi
export LD_LIBRARY_PATH="$HERE/lib${DRV:+:$DRV}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$HERE/bin/AreTomo3_2.2.2" "$@"
