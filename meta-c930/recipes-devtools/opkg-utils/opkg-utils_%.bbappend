# The image needs the POSIX-shell alternatives utility, not Python package-feed helpers.
# Avoid pulling a complete target Python runtime into the minimal C930 rootfs.
PACKAGECONFIG:remove:class-target = "python"
