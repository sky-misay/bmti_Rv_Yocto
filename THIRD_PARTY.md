# Third-party notices

The root MIT license covers the new build and synchronization scripts. Original
copyright notices and licenses continue to apply to imported material.

- `components/opensbi`: existing OpenSBI fork at commit
  `25e5f84f10ea8a82aae8be7da37ea2e49a04dc7b`; BSD-2-Clause and notices retained
  in `COPYING.BSD` and `ThirdPartyNotices.md`.
- `meta-c930` Python packaging backports and `python3-manifest.json`: derived
  from the pinned Yocto/OpenEmbedded metadata, MIT; original attribution is retained.
- `tests/run-via-uboot.py`: existing NoName C930 boot verifier, MIT.
- Linux and U-Boot live in their respective repositories with the original GPL
  licenses and source history intact.
- LLVM source is downloaded as the locked 18.1.8 source archive and retains
  Apache-2.0 WITH LLVM-exception and other upstream notices.
- The native Pseudo change is adapted from [Richard Purdie’s openat2
  compatibility patch](https://patchwork.yoctoproject.org/project/yocto/patch/20260112221224.774302-1-richard.purdie%40linuxfoundation.org/).
  It applies to Pseudo's LGPL-2.1-only code.
- XuanTie QEMU and its pinned subprojects retain their upstream licenses.
  The local build registers the existing C930V model as bmti_rv. Meson and
  Tomli are built from their Git source checkouts for QEMU's Python environment.
- Docker/Moby, containerd, runc, libseccomp, Go, zsh, Oh My Zsh and tini are
  acquired as source under `work/`; their respective upstream license files
  remain in those source trees. They are not relicensed by this repository.
