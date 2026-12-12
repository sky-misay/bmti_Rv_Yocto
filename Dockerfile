FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
# Only the basic Ubuntu bootstrap tools are packaged. Target software is source-built.
RUN apt-get update && apt-get install -y --no-install-recommends \
    sudo build-essential git git-lfs ca-certificates curl wget python3 python3-git \
    python3-yaml python3-jinja2 python3-pexpect gawk diffstat chrpath cpio unzip \
    xz-utils zstd socat texinfo locales patch rsync bison flex bc pkg-config \
    cmake ninja-build libssl-dev libelf-dev libncurses-dev autoconf automake \
    libtool gettext gperf && locale-gen en_US.UTF-8 \
    && useradd -m -u 1000 -s /bin/bash builder
ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
USER builder
WORKDIR /home/builder/c930
ENTRYPOINT ["/bin/bash"]
