SUMMARY = "C930 openEuler Embedded image built from source"
LICENSE = "MIT"
inherit core-image
IMAGE_INSTALL = "packagegroup-core-boot kernel-modules"
IMAGE_LINGUAS = ""
IMAGE_FEATURES = "empty-root-password"
IMAGE_FSTYPES = "${@'cpio' if d.getVar('C930_VARIANT') == 'paladin' else 'cpio cpio.xz ext4'}"
