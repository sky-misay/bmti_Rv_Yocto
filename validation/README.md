# C930 验收记录

2026-12-13 在 WSL 2 Ubuntu 22.04 上执行三次 `./c930 build all`，分别指定
`main`、`single` 和 `paladin`。各分支使用独立输出目录，复用本地源码和编译缓存。
完整内核使用 GCC 12.3.0。三个 SDK 都通过了 GCC、G++、Clang、Clang++ 的
RISC-V 程序编译和 QEMU 用户模式运行检查。LLVM 18.1.8 的 C930 Pass、RVV、GPU 代码生成与
内核对象验证详见 [LLVM 验收](https://github.com/sky-misay/bmti_Rv_LLVM/blob/main/framework/validation.json)。

## 本地源码镜像

| 构建 | 在线核数 | initramfs (MiB) | 直启测试 (秒) | U-Boot 测试 (秒) | 正常启动到串口登录提示 (秒) |
| --- | ---: | ---: | ---: | ---: | ---: |
| main | 4 | 26.82 | 3.722 | 3.850 | 7.398 |
| single | 1 | 24.81 | 3.020 | 3.190 | 6.906 |
| paladin | 4 | 48.80 | 1.367 | 1.820 | 5.859 |

前两列耗时从运行模拟器到早期用户空间检查完成并关机，使用同一份未经改动的 initramfs，
内核参数指定 `rdinit=/bin/sh`。最后一列另起一次模拟器，使用默认 init，随后登录、检查 PID 1、
系统版本和核数并关机。每项为一次本机 QEMU TCG 样本，受宿主负载影响，无法推算真实帕拉丁或板卡耗时。
各分支 JSON 中保留内核、固件、U-Boot 和 initramfs 的 SHA-256、版本和检查结果。

主线和单核使用 Zstd，帕拉丁使用未压缩 cpio。原始 cpio 增加了载入字节数，需要预留足够的内存。
`checksum.json` 记录单独的 U-Boot legacy 数据 CRC 试验。默认主线拒绝损坏的载荷，
帕拉丁跳过该项可选校验，两者都能通过 `verify` 改回对应行为。没有执行损坏载荷。
常用的原始 Image 加 booti 路径本身不会执行 legacy 载荷 CRC，不能把时间差全部归因于 CRC。

## 构建、同步与边界

- `build.json` 记录各项任务统计和 SDK 检查。单独重编 `net/8021q/vlan.o` 并链接 `8021q.ko` 后，
  全局模块清单和符号表的 SHA-256 保持一致，随后主线全量构建通过。
- 宿主与断网容器各通过 7 个同步测试，覆盖两个本地工作副本、冲突保护和新机器初始化。
  `docker-sdk.log` 记录 SDK 与同步测试，`docker-main.json` 记录 Ubuntu 22.04 容器在
  `--network none` 下复用本机缓存执行全量命令后验证的两种启动路径。
- `comparison.json` 为另一组较大 rootfs 测试夹具的比较，使用相同内容分别测量 XZ 基线、
  Zstd 和未压缩路径。它没有用于本次源码镜像构建，耗时也不能与本表混算。
- 构建日志保留上游层的版本偏好等警告。串口日志有 syscon-poweroff 探测返回 -16、
  initramfs 关机时 devtmpfs 忙和根目录无法卸载的提示，三组均正常断电退出。
- 目标开发镜像的本地串口允许 root 空密码登录，不提供 SSH，测试时禁用网络。
  联网部署前需设置安全登录策略。VMware、第二台实体电脑和帕拉丁实机尚未验收。
