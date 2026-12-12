SUMMARY = "C930 OpenSBI generic platform built from pinned local source"
LICENSE = "BSD-2-Clause"
LIC_FILES_CHKSUM = "file://COPYING.BSD;md5=42dd9555eb177f35150cf9aa240b61e5"
inherit deploy nopackages externalsrc
EXTERNALSRC = "${C930_OPENSBI_SOURCE}"
EXTERNALSRC_BUILD = "${WORKDIR}/opensbi-build"
S = "${EXTERNALSRC}"
PROVIDES += "opensbi"
DEPENDS = "virtual/${TARGET_PREFIX}gcc"
COMPATIBLE_MACHINE = "c930-virt"
OPENEULER_FETCH = "disable"
DISABLE_OPENEULER_SOURCE_MAP = "1"
OPENEULER_SRC_URI_REMOVE = ""
SRC_URI = ""
do_compile() {
    oe_runmake -C ${S} O=${B} CROSS_COMPILE=${TARGET_PREFIX} PLATFORM=generic PLATFORM_RISCV_XLEN=64 PLATFORM_RISCV_ISA=rv64gc PLATFORM_RISCV_ABI=lp64d
}
do_deploy() {
    install -d ${DEPLOYDIR}
    install -m0644 ${B}/platform/generic/firmware/fw_dynamic.bin ${DEPLOYDIR}/fw_dynamic.bin
    install -m0644 ${B}/platform/generic/firmware/fw_dynamic.elf ${DEPLOYDIR}/fw_dynamic.elf
    install -m0644 ${B}/platform/generic/firmware/fw_jump.elf ${DEPLOYDIR}/fw_jump.elf
}
addtask deploy after do_compile before do_build
