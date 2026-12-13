FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI:remove = "file://interpreter.patch"
SRC_URI:append = " file://c930-installer-interpreter.patch"
