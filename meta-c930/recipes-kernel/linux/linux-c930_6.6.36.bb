SUMMARY = "C930 openEuler Linux kernel from the local pinned source checkout"
LICENSE = "GPL-2.0-only"
LIC_FILES_CHKSUM = "file://COPYING;md5=6bc538ed5bd9a7fc9398086aedcd7e46"
inherit kernel externalsrc
EXTERNALSRC = "${C930_KERNEL_SOURCE}"
EXTERNALSRC_BUILD = "${WORKDIR}/kernel-build"
S = "${EXTERNALSRC}"
KBUILD_DEFCONFIG = "c930_openeuler_defconfig"
KCONFIG_MODE = "--alldefconfig"
COMPATIBLE_MACHINE = "c930-virt"
RPROVIDES:${KERNEL_PACKAGE_NAME}-image += "kernel-img"
OPENEULER_FETCH = "disable"
DISABLE_OPENEULER_SOURCE_MAP = "1"
OPENEULER_SRC_URI_REMOVE = ""
SRC_URI = ""
do_c930_module() {
    test -n "${C930_MODULE_PATH}"
    oe_runmake -C ${S} O=${B} M=${C930_MODULE_PATH} modules
}
addtask c930_module after do_compile
