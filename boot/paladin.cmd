# Source example for the c930-paladin-fastboot branches.
# Load Image, uncompressed rootfs.cpio and the actual Paladin board DTB first.
# Define kernel_addr_r, ramdisk_addr_r, fdt_addr_r and initrd_size from that load.
# Board addresses and memory layout must come from the simulator/board configuration.
setenv verify no
booti ${kernel_addr_r} ${ramdisk_addr_r}:${initrd_size} ${fdt_addr_r}
