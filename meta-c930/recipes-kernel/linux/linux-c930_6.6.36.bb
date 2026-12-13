SUMMARY = "C930 openEuler Linux kernel from the local pinned source checkout"
LICENSE = "GPL-2.0-only"
LIC_FILES_CHKSUM = "file://COPYING;md5=6bc538ed5bd9a7fc9398086aedcd7e46"
inherit kernel externalsrc
EXTERNALSRC = "${C930_KERNEL_SOURCE}"
EXTERNALSRC_BUILD = "${WORKDIR}/kernel-build"
S = "${EXTERNALSRC}"
KBUILD_DEFCONFIG = "c930_openeuler_defconfig"
# externalsrc + kernel.bbclass does not process KBUILD_DEFCONFIG by itself.
do_configure:prepend() {
    install -m 0644 ${S}/arch/riscv/configs/${KBUILD_DEFCONFIG} ${B}/.config
}
do_configure:append() {
    case "${C930_VARIANT}" in
        main) grep -qx 'CONFIG_LOCALVERSION="-c930-openeuler"' ${B}/.config ;;
        single) grep -qx 'CONFIG_LOCALVERSION="-c930-single-core"' ${B}/.config
                grep -qx '# CONFIG_SMP is not set' ${B}/.config ;;
        paladin) grep -qx 'CONFIG_LOCALVERSION="-c930-paladin-fastboot"' ${B}/.config
                 ! grep -q '^CONFIG_RD_.*=y' ${B}/.config || bbfatal "Expected raw cpio only" ;;
        *) bbfatal "Unknown C930 variant" ;;
    esac
    if [ "${C930_VARIANT}" != single ]; then
        grep -qx 'CONFIG_NR_CPUS=4' ${B}/.config
    fi
}
COMPATIBLE_MACHINE = "c930-virt"
RPROVIDES:${KERNEL_PACKAGE_NAME}-image += "kernel-img"
OPENEULER_FETCH = "disable"
DISABLE_OPENEULER_SOURCE_MAP = "1"
OPENEULER_SRC_URI_REMOVE = ""
SRC_URI = ""
do_c930_module() {
    unset CFLAGS CPPFLAGS CXXFLAGS LDFLAGS MACHINE
    test -n "${C930_MODULE_PATH}"
    oe_runmake -C ${B} ${C930_MODULE_PATH}/ ${KERNEL_EXTRA_ARGS}
    order="${B}/${C930_MODULE_PATH}/modules.order"
    test -s "$order" || bbfatal "No module enabled in ${C930_MODULE_PATH} for this defconfig"
    # The in-tree .ko targets run modpost and final linking. Kbuild regenerates
    # its top-level order for these targets, so keep the full image order intact.
    backup=$(mktemp -d ${T}/c930-module.XXXXXX)
    for f in modules.order Module.symvers; do
        if [ -f ${B}/$f ]; then cp ${B}/$f "$backup/"; fi
    done
    targets=$(sed 's/\.o$/.ko/' "$order")
    # BitBake clears its shell EXIT trap on success. Use a subshell so that
    # the complete module list is restored before returning to the task.
    (
        trap 'for f in modules.order Module.symvers; do
            if [ -f "$backup/$f" ]; then
                cp "$backup/$f" "${B}/$f" || exit 1
            else
                rm -f "${B}/$f" || exit 1
            fi
        done' EXIT
        oe_runmake -C ${B} $targets ${KERNEL_EXTRA_ARGS}
    )
    for target in $targets; do
        test -s "${B}/$target"
        bbnote "C930_MODULE_READY ${B}/$target"
    done
}
addtask c930_module after do_compile
