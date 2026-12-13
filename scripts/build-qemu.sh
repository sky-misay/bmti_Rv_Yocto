#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Assemble only pinned local checkouts. No Git, Meson or pip downloads.
set -euo pipefail
base=$(cd -- "$(dirname -- "$0")/.." && pwd)
work=${C930_WORK:-"$base/work"}
sources="$work/sources"
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1
key=$({ sha256sum < "$0"; python3 -c 'import json,sys
for k,v in sorted(json.load(open(sys.argv[1]))["repositories"].items()):
    if k.startswith("qemu"): print(k,v["commit"])' "$base/sources.lock.json"; } | sha256sum | cut -c1-16)
stage="$work/qemu/$key"
src="$stage/qemu"
out="$stage/build"
mkdir -p "$out"
if [[ ! -f "$stage/.prepared" ]]; then
    mkdir -p "$src/python/wheels"
    # The upstream tree also contains wheels. Rebuild the Python tools locally.
    rsync -a --exclude=.git --exclude=/python/wheels/ "$sources/qemu/" "$src/"
    for sub in berkeley-softfloat-3 berkeley-testfloat-3 dtc keycodemapdb; do
        rsync -a --exclude=.git "$sources/qemu-$sub/" "$src/subprojects/$sub/"
        if [[ -d "$src/subprojects/packagefiles/$sub" ]]; then
            rsync -a "$src/subprojects/packagefiles/$sub/" "$src/subprojects/$sub/"
        fi
    done
    for tool in tomli meson; do
        rsync -a --exclude=.git "$sources/qemu-$tool/" "$stage/$tool/"
    done
    (cd "$stage/tomli" && python3 -c 'from setuptools import setup
setup(name="tomli",version="2.0.1",package_dir={"":"src"},packages=["tomli"])' bdist_wheel -d "$src/python/wheels")
    (cd "$stage/meson" && python3 setup.py bdist_wheel -d "$src/python/wheels")
    # bmti_rv uses the upstream XuanTie C930V ISA, including its identity CSRs.
    python3 - "$src/target/riscv/cpu.c" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
text = p.read_text()
marker = '    DEFINE_VENDOR_CPU(TYPE_RISCV_CPU_C930V,  MXL_RV64,  rv64_xt_c930v_cp_cpu_init),'
if text.count(marker) != 1:
    raise SystemExit('Expected the pinned C930V CPU model')
p.write_text(text.replace(marker, marker + '\n    DEFINE_VENDOR_CPU(RISCV_CPU_TYPE_NAME("bmti_rv"), MXL_RV64, rv64_xt_c930v_cp_cpu_init),'))
PY
    touch "$stage/.prepared"
fi
cd "$out"
if [[ ! -e build.ninja ]]; then
    "$src/configure" --target-list=riscv64-softmmu,riscv64-linux-user \
      --disable-download --disable-install-blobs --disable-docs --disable-gtk \
      --disable-sdl --disable-opengl --disable-vnc --disable-werror --disable-slirp \
      --enable-fdt=internal --disable-tools --disable-guest-agent
fi
ninja -j "${JOBS:-4}" qemu-system-riscv64 qemu-riscv64
./qemu-system-riscv64 -cpu help | grep -w bmti_rv
ln -sfnT "$out" "$work/qemu/current"
echo "C930_QEMU_READY $out"
