# Copyright OpenEmbedded Contributors
# SPDX-License-Identifier: MIT
# Backport from Poky yocto-4.1.4 (520034d7331415947202c6148f6f772e2e3b66d5).
inherit python_pep517 python3native python3-dir setuptools3-base
DEPENDS += "python3-hatchling-native"
