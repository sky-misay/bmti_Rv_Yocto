#!/usr/bin/env bash
# Base OS tooling only. C930 toolchains, images and Docker are separate source builds.
set -euo pipefail
. /etc/os-release
[[ $ID = ubuntu && $VERSION_ID = 22.04 ]]
sudo apt-get update
sudo apt-get install -y build-essential git git-lfs ca-certificates curl wget \
  python3 python3-dev python3-git python3-yaml python3-jinja2 python3-pexpect python3-pip \
  gawk diffstat chrpath cpio unzip xz-utils zstd lz4 socat texinfo locales \
  patch rsync bison flex bc pkg-config cmake ninja-build libssl-dev libelf-dev \
  libncurses-dev autoconf automake libtool gettext gperf iptables \
  python3-wheel python3-venv python3-setuptools libglib2.0-dev libpixman-1-dev zlib1g-dev \
  libgnutls28-dev libtasn1-6-dev libxml2-dev
if ! locale -a | grep -Eqi '^en_US\.(utf8|utf-8)$'; then
  echo 'en_US.UTF-8 UTF-8' | sudo tee -a /etc/locale.gen >/dev/null
  sudo locale-gen
fi
