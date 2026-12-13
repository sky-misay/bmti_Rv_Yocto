# Backport the upstream tar/openat2 compatibility fix without binary shims.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI:append = " file://0001-pseudo-intercept-openat2-syscall.patch"
# We build for this very host, not for redistribution to older glibc hosts.
OPENEULER_REPO_NAMES = "yocto-pseudo"
SRC_URI:remove = "file://oee_archive/pseudo/pseudo-prebuilt-2.33.tar.xz;subdir=${BP}/prebuilt;name=prebuilt file://older-glibc-symbols.patch http://downloads.yoctoproject.org/mirror/sources/pseudo-prebuilt-2.33.tar.xz;subdir=git/prebuilt;name=prebuilt"
