# C930 openEuler 源码构建与同步

主线面向 C930 的 openEuler Linux 6.6.36 开发，工程分为四个仓库：

| 仓库 | 内容 |
| --- | --- |
| bmti_Rv_Yocto | 本仓库：环境入口、Yocto 层、固定源码清单、Docker/zsh 源码构建、同步与验收脚本 |
| [bmti_Rv_Kernel](https://github.com/sky-misay/bmti_Rv_Kernel) | 保留上游历史的内核，C930 多核、单核、帕拉丁分支 |
| [bmti_Rv_Uboot](https://github.com/sky-misay/bmti_Rv_Uboot) | 保留上游历史的 S-mode U-Boot，普通与帕拉丁启动设置 |
| [bmti_Rv_LLVM](https://github.com/sky-misay/bmti_Rv_LLVM) | LLVM 18.1.8 源码构建、C930 驱动与 Pass、GPU 代码生成检查 |

## Ubuntu 22.04 环境

支持 x86_64 Ubuntu 22.04 的 WSL 2 和普通 Linux/VMware 环境。源码、缓存和输出应位于
Linux 文件系统，避免 `/mnt/c`、共享文件夹、SMB 和带空格的路径。建议至少 16 GiB 内存和
150 GiB 空闲磁盘。多分支全量构建建议预留 220 GiB。`JOBS=4` 是保守起点，
`C930_TASKS` 控制可同时运行的 BitBake 任务数，默认不超过 4。

WSL 的虚拟磁盘可以放在 Windows D 盘，但 Linux 内部仍在家目录构建。
本次 WSL 实测记录放在 `validation/`；VMware 的实际验收由使用者执行。

```bash
git clone https://github.com/sky-misay/bmti_Rv_Yocto.git ~/c930/repos/bmti_Rv_Yocto
cd ~/c930/repos/bmti_Rv_Yocto
# 仅安装通用基础工具；C930 编译器、SDK、镜像和 Docker 走源码构建。
bash scripts/install-host-base.sh
./c930 doctor
./c930 setup --activate
./c930 build all
python3 tests/validate_source_image.py
```

`setup` 获取固定源码，构建 Go 的 C 引导链、Docker、containerd、runc、libseccomp、
zsh 和 Oh My Zsh，准备镜像源码缓存。`--activate` 安装本地编出的 Docker 服务；
已有其它 Docker 服务运行时会保留现有服务并停止激活。Docker 服务需要 systemd，
第一次加入 docker 组后须重新登录。只想准备项目源码时运行 `./c930 fetch --all`。
其他电脑首次获取私有仓库前，需先配置相应 Git 账号。源码先集中获取，之后的编译可断网。

基础 Ubuntu 系统、C/C++ 引导编译器、Python、Git、make 等通用工具允许使用系统包。
交叉 GCC、目标 glibc、内核、U-Boot、OpenSBI、LLVM、rootfs 与新增运行时均从本地源码构建。
不下载二进制交叉工具链、发行版 rootfs、RPM/DEB 目标包、LLVM SDK、二进制 Go 引导包或远端 sstate。

Go 从官方 C 实现的 1.4 引导，逐级构建 1.17、1.20、1.22、1.24；Docker 使用本地 vendored
源码，关闭 Go 的工具链自动下载与模块代理。版本和哈希在 `host-runtime.lock.json`。

## 全量与模块构建

```bash
./c930 fetch --all           # 项目源码、LLVM 归档、QEMU 子项目和镜像依赖
./c930 build all             # 镜像、内核、固件与 LLVM 工具
./c930 build kernel
./c930 build uboot
./c930 build opensbi
./c930 build qemu
./c930 build rootfs
./c930 build llvm
./c930 build sdk
./c930 build modules                      # 所有已启用模块
./c930 build modules --module net/8021q    # 只生成指定子目录的模块
```

构建阶段设置 `BB_NO_NETWORK=1`，配置、编译和安装任务不允许联网。
openEuler 自己的 Git 获取器也检查此开关；缓存不全时会停止，回到 `fetch --all` 补齐。
目标源码仓库和元数据固定到提交，归档由 SHA-256 校验。OpenSBI 的既有适配源码保存在
`components/opensbi/`，逐文件校验清单避免依赖另一个无法读取的私有仓库。

`C930_WORK` 指定源码/缓存/输出根目录，默认是本仓库的 `work/`。
本地 sstate 仅复用当前源码构建结果；不配置外部二进制缓存。
镜像位于 `work/build-<variant>/tmp/deploy/images/c930-virt/`。
本机开发 SDK 使用 Yocto 的 `build-sysroots` 汇总已生成的交叉工具、目标头文件和库。
它与此工作目录绑定，移动工程后需重新生成。全量构建会用 GCC、G++、Clang、Clang++
编译 C/C++ 程序，并在源码构建的 QEMU 用户模式下运行。单独运行 `build sdk`
可先生成 GCC 环境，已有 LLVM 和 QEMU 时一并执行验证。

```bash
source "${C930_WORK:-$PWD/work}/build-main/sdk/environment-setup"
printf '#include <stdio.h>\nint main(void){puts("C930");}\n' > /tmp/c930-demo.c
bmti-cc /tmp/c930-demo.c -o /tmp/c930-demo
"$C930_QEMU" -cpu bmti_rv -L "$SYSROOT" /tmp/c930-demo
```

模拟器使用固定的 XuanTie QEMU 源码，`bmti_rv` 复用 C930V 模型。
Meson、Tomli、DTC、SoftFloat、TestFloat 和 keycodemapdb 也从固定源码准备。
系统模式和用户模式程序位于 `work/qemu/current/`。本开发镜像在本机串口允许 root 空密码登录，
没有 SSH 服务，测试使用 `-nic none`。如需联网，请先为目标系统配置账号与密码。

开发自己的改动时，在 `work/sources/kernel`、`uboot` 或 `llvm` 中修改相应源码；
分支切换前会保护未提交改动。发行基线更新后应重新生成、审核固定源码清单。

## 三个内核/启动分支

| 参数 | Git 分支 | 行为 |
| --- | --- | --- |
| main | main | 默认多核，最大 4 核，Zstd initramfs 带内容校验，继续兼容既有 XZ |
| single | c930-single-core | 内核禁用 SMP，真正单核编译；验证时仅提供一个 hart |
| paladin | c930-paladin-fastboot | 禁用压缩 initramfs，生成 raw cpio；U-Boot preboot 设置 verify=no |

```bash
./c930 fetch --all --variant single
./c930 build all --variant single
./c930 fetch --all --variant paladin
./c930 build all --variant paladin
```

每个 variant 使用独立构建目录。共用源码目录时，脚本对构建和分支切换加锁。
已完成一次 `fetch --all` 时，三个变体都能复用这一份源码缓存。
主线保留 XuanTie/RV64/向量、virt、模块、容器、ext4 等能力，关闭无关 SoC、KVM、ACPI、
分析与内存/调度器调试检查。`EXPERT` 可令 `DEBUG_KERNEL` 总开关仍为 y，具体昂贵检查保持关闭。
物理板 DTB、外设与帕拉丁内存布局仍需结合实际板级配置验证。

Linux RISC-V `Image` 已是未压缩内核。启动时 `Verifying Checksum` 通常来自 U-Boot 的
legacy image 数据 CRC；`verify=no` 关闭这项可选数据校验，结构和头部检查仍保留，
也不删除必须执行的 FIT 签名策略。帕拉丁分支另外使用未压缩 `rootfs.cpio`，直接避免
Linux 解压开销。已有保存的 U-Boot 环境可能覆盖 preboot，可用 `printenv verify preboot` 核对。
`boot/paladin.cmd` 使用板级环境变量，不假设帕拉丁的加载地址。

## LLVM 单独构建

`bmti_Rv_LLVM/build.sh all` 从固定的 LLVM 18.1.8 源码归档构建 Clang、LLD、开发头文件、
CMake 配置、opt/llc/llvm-config/objdump/readelf 等工具，启用 RISCV、X86、NVPTX、AMDGPU。
`build.sh pass` 可单独构建 C930 Pass，`build.sh test` 检查本次安装、RVV 指令和 Pass。
`./c930 build llvm` 和全量构建共用这份脚本，默认安装在 `work/llvm/toolchains/llvm-18.1.8`。
应用开发时设置 `LLVM_BIN` 指向本次源码安装目录，用本次 `build sdk` 生成的 sysroot。
GPU 示例只证明目标代码生成，不表示实际 GPU 或 NPU 运行通过。

## Docker 与 Oh My Zsh

```bash
./c930 host fetch
./c930 host build all
bash scripts/activate-host-runtime.sh
# 如需修改默认 shell，显式添加 --default-shell。
```

Dockerfile 只提供 Ubuntu 22.04 基础宿主。先在宿主准备完整源码缓存，再可用断网容器编译：

```bash
DOCKER_BUILDKIT=0 docker build -t c930-builder:22.04 .
docker run --rm --network none -v "$PWD:$PWD" -w "$PWD" \
  c930-builder:22.04 -lc './c930 build all'
```

保留宿主绝对路径，避免破坏 CMake 缓存、Git 对象路径与源码链接。
上述命令按默认的仓内 `work/` 编写，自定义工作目录时需一并挂载并传入 `C930_WORK`。
容器中的 UID 为 1000，其他 UID 可用 Docker 的 `--user` 参数匹配工作目录所有者。
WSL 和 VMware 都使用相同的 `c930` 入口。WSL 宿主的构建结果与容器验收结果分别记录。

## 两台 WSL、NAS、Forgejo 与 GitHub 同步

两台电脑各自使用本机的开发仓库，通过同一组服务端仓库交换提交。第二台电脑可先只克隆 Yocto。
先把 `sync.example.json` 复制为 `sync.local.json`，修改本机四个路径和端点。
`sync.local.json` 不入库，密码/令牌由 SSH 或 Git credential helper 提供。

```bash
cp -n sync.example.json sync.local.json    # 修改本机路径、端点，首次配置一次即可
./c930 sync --init --apply                 # 第二台电脑补齐缺少的本地仓库
./c930 sync                    # 获取状态并展示计划，不发布
./c930 sync --source local --apply
./c930 sync --source github --apply
./c930 sync --source forgejo --apply
./c930 sync --source nas --apply
# 临时从指定 GitHub 仓库读取；这个临时源只读，不会被回推。
./c930 sync --repo kernel --source-url https://github.com/OWNER/REPO.git --apply
```

可在 `endpoints` 中增加另一台电脑的 bare Git/SSH 地址。常规情形下两台 WSL 都同步同一个
NAS/Forgejo，即可完成往返交换。先提交本机工作再同步；有分叉时停止并保留双方提交，
手动合并后重跑。不会 force push、删除远端分支、重写标签或覆盖未提交文件。
多端推送不能构成跨服务器事务；若某一端中断，已完成的端保留结果，恢复后可重复执行。

在 Windows 资源管理器先登录 NAS 共享。示例 NAS 端点使用 `transport: windows-smb`
和 `//服务器/共享名/仓库.git`，由 Windows Git 处理服务端对象和锁文件，WSL 无需挂载 SMB。
Windows Git 需要在 WSL 的 PATH 中，或通过 `C930_WINDOWS_GIT` 指定其 Linux 路径。
普通 Linux/VMware 可将 NAS 端点改为原生 CIFS 挂载路径或 SSH Git 地址。
Windows Git Credential Manager 已登录时，WSL 可选择：

```bash
git config --global credential.helper "$PWD/scripts/windows-credential-helper.sh"
```

NAS 的新 bare 仓库位于 `Codes/riscv/linux/openeuler/c930-mainline/`。
既有 `bmti_rv` 和 K3 发布仓库保留原样。

## 验收

```bash
python3 -m unittest discover -s tests -v
for variant in main single paladin; do
    python3 tests/validate_source_image.py --variant "$variant" || break
    python3 tests/validate_console.py --variant "$variant" || break
done
```

`validate_source_image.py` 使用当前工作目录中实际生成的固件、内核和未改动的 initramfs。
它从目标系统的 /bin/sh 读取发行版、版本、元数据提交、核数和内核标识，验证正常关机，
并核对 U-Boot 移交的设备树和内存区间。报告保存在 `work/validation/<variant>/`。
`validate_console.py` 另用默认 init 直启到串口登录，核对 PID 1、root 身份、核数和版本，
执行关机。串口日志与验证结果在对应目录下的 `console/` 中。

`tests/validate_variants.py` 接受本机已经存在的 openEuler 测试夹具，比较基线、主线、
单核、未压缩分支的直启与 U-Boot 路径，主线/单核使用带内容校验的 Zstd。它不下载二进制；测试夹具不作为源码构建依赖。
`tests/validate_uboot_checksum.py` 用故意损坏的 legacy payload 验证出厂默认值和手动设置的
`verify=yes`、`verify=no`。只运行 `bootm start`，不会执行损坏的载荷。先构建主线和
帕拉丁镜像，两组试验共用主线构建的 mkimage。

```bash
work=${C930_WORK:-"$PWD/work"}
for variant in main paladin; do
    images="$work/build-$variant/tmp/deploy/images/c930-virt"
    expected=yes
    if [ "$variant" = paladin ]; then expected=no; fi
    python3 tests/validate_uboot_checksum.py --expect-default "$expected" \
        --qemu "$work/qemu/current/qemu-system-riscv64" \
        --firmware "$images/fw_dynamic.bin" --uboot "$images/u-boot.bin" \
        --mkimage "$work/build-main/tmp/sysroots-components/x86_64/u-boot-tools-native/usr/bin/mkimage" \
        --output "$work/validation/$variant/checksum" || break
done
```

QEMU 时序只作为本机参考；帕拉丁和物理板的速度需要实际环境测量。
