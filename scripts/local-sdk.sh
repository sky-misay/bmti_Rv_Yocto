#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Use only this build's native cross tools and target development sysroot.
set -euo pipefail
work=${C930_WORK:?}
variant=${1:?}
build=$work/build-$variant
sysroot=$build/tmp/sysroots/c930-virt
cross=$build/tmp/sysroots/x86_64/usr/bin/riscv64-openeuler-linux
framework=$work/sources/llvm/framework
llvm=${LLVM_INSTALL_PREFIX:-"${LLVM_WORK:-$work/llvm}/toolchains/llvm-18.1.8"}
qemu=$work/qemu/current/qemu-riscv64
out=$build/sdk
mkdir -p "$out"
test -x "$cross/riscv64-openeuler-linux-gcc"
test -s "$sysroot/usr/include/stdio.h"
test -s "$sysroot/usr/lib/riscv64-openeuler-linux/12.3.0/crtbegin.o"
cat > "$out/environment-setup" <<EOF
# Source this file from Bash or Zsh in the current build workspace.
export SYSROOT="$sysroot"
export GCC_INSTALL_DIR="$sysroot/usr/lib/riscv64-openeuler-linux/12.3.0"
export LLVM_BIN="$llvm/bin"
export CROSS_COMPILE=riscv64-openeuler-linux-
export PATH="$cross:$framework/scripts:$llvm/bin:\$PATH"
export CC="riscv64-openeuler-linux-gcc --sysroot=$sysroot"
export CXX="riscv64-openeuler-linux-g++ --sysroot=$sysroot"
export C930_QEMU="$qemu"
EOF
source "$out/environment-setup"
printf '%s\n' '#include <stdio.h>' 'int main(void) { puts("C930-C-OK"); return 0; }' > "$out/test.c"
printf '%s\n' '#include <iostream>' 'int main() { std::cout << "C930-CXX-OK" << std::endl; }' > "$out/test.cpp"
riscv64-openeuler-linux-gcc --sysroot="$SYSROOT" "$out/test.c" -o "$out/gcc.elf"
riscv64-openeuler-linux-g++ --sysroot="$SYSROOT" "$out/test.cpp" -o "$out/gxx.elf"
bins=(gcc gxx)
if [[ -x "$LLVM_BIN/clang" ]]; then
    bmti-cc "$out/test.c" -o "$out/clang.elf"
    bmti-cxx "$out/test.cpp" -o "$out/clangxx.elf"
    bins+=(clang clangxx)
fi
for compiler in "${bins[@]}"; do
    program="$out/$compiler.elf"
    riscv64-openeuler-linux-readelf -h "$program" | grep -F RISC-V
    if [[ -x "$qemu" ]]; then
        result=$("$qemu" -cpu bmti_rv -L "$SYSROOT" "$program")
        case "$compiler" in
            *xx) test "$result" = C930-CXX-OK ;;
            *) test "$result" = C930-C-OK ;;
        esac
        echo "$compiler $result"
    fi
done
echo "C930_SDK_READY $out/environment-setup"
