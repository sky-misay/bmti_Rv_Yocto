SUMMARY = "C930 openEuler Embedded image built from source"
LICENSE = "MIT"
inherit core-image
IMAGE_INSTALL = "packagegroup-core-boot kernel-modules"
IMAGE_LINGUAS = ""
IMAGE_FEATURES = "empty-root-password"
IMAGE_FSTYPES = "${@'cpio' if d.getVar('C930_VARIANT') == 'paladin' else 'cpio cpio.zst ext4'}"
CONVERSION_CMD:zst = "zstd -f --check -1 -T1 -c ${IMAGE_NAME}${IMAGE_NAME_SUFFIX}.${type} > ${IMAGE_NAME}${IMAGE_NAME_SUFFIX}.${type}.zst"

# The minimal simulator has no NIC, sshd or separate shadow package. Keep
# permission rules for files present in the image and allow manual ifup eth0.
ROOTFS_POSTPROCESS_COMMAND:append = " c930_minimal_init; "
c930_minimal_init() {
    rules="${IMAGE_ROOTFS}${sysconfdir}/default/openeuler-volatiles/00_core"
    if [ -f "$rules" ]; then
        for p in /etc/securetty /etc/shadow /etc/ssh/sshd_config; do
            if [ ! -e "${IMAGE_ROOTFS}$p" ]; then
                sed -i "\\| $p |d" "$rules"
            fi
        done
    fi
    net="${IMAGE_ROOTFS}${sysconfdir}/network/interfaces"
    if [ -f "$net" ]; then sed -i '/^auto eth0$/d' "$net"; fi
}
