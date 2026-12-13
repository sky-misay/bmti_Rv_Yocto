# Keep the source-built host Python aligned with the pinned Kirkstone recipe.
# The openEuler target Python remains independent of this bootstrap interpreter.
require recipes-devtools/python/python3_3.10.9.bb
inherit native
PN = "python3-native"
BPN = "python3"
PV = "3.10.9"
BBCLASSEXTEND = ""
# This is a directly inherited native recipe, so map dependencies explicitly.
# native.bbclass only performs automatic mapping for BBCLASSEXTEND variants.
DEPENDS = "bzip2-replacement-native libffi-native bzip2-native openssl-native sqlite3-native zlib-native gettext-native xz-native libxcrypt-native util-linux-libuuid-native libtirpc-native libnsl2-native autoconf-archive-native ncurses-native"
FILESEXTRAPATHS:prepend := "${COREBASE}/meta/recipes-devtools/python/python3:"
OPENEULER_FETCH = "disable"
DISABLE_OPENEULER_SOURCE_MAP = "1"
OPENEULER_SRC_URI_REMOVE = ""
