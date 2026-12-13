FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
# Only the basic Ubuntu bootstrap tools are packaged. Target software is source-built.
RUN apt-get update && apt-get install -y --no-install-recommends \
    sudo build-essential git git-lfs ca-certificates curl wget python3 python3-dev python3-git \
    python3-yaml python3-jinja2 python3-pexpect gawk diffstat chrpath cpio unzip \
    xz-utils zstd socat texinfo locales patch rsync bison flex bc pkg-config \
    cmake ninja-build libssl-dev libelf-dev libncurses-dev autoconf automake \
    libtool gettext gperf python3-pip python3-wheel python3-venv python3-setuptools \
    libglib2.0-dev libpixman-1-dev zlib1g-dev && locale-gen en_US.UTF-8 \
    && useradd -m -u 1000 -s /bin/bash builder
ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
# BitBake checks lz4c. Match the Ubuntu host development headers detected
# by QEMU and LLVM when reusing the host's local build directories.
RUN apt-get update && apt-get install -y --no-install-recommends \
    lz4 libgnutls28-dev libtasn1-6-dev libxml2-dev \
    && rm -rf /var/lib/apt/lists/*
USER builder
WORKDIR /home/builder/c930
ENTRYPOINT ["/bin/bash"]
