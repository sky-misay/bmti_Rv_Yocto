# openEuler's test-removal patch touches autotools inputs and triggers aclocal
# during the m4 bootstrap, which would introduce an automake <-> m4 cycle.
# Keep the upstream bootstrap recipe and the independent UBSAN fix.
SRC_URI:remove = "file://0001-Delete-test-execute_sh.patch"
