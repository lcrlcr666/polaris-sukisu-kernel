# polaris-sukisu-kernel

Xiaomi Mi MIX 2S（polaris / SDM845）内核 **4.19.325** + **SukiSU-Ultra** 的 GitHub Actions 构建仓库。

- 内核源码：`duckyduckG/android_kernel_xiaomi_sdm845_419`（`perf` 分支，4.19.325，含 polaris 板级配置）
- Root：`SukiSU-Ultra`（非 GKI 接入，`drivers/kernelsu`）
- 打包：复用原厂 boot.img 的 header + ramdisk + DTB（`Image.gz` + 14 个 DTB 块）

> 为什么要开 `CONFIG_KPROBES`：SukiSU 的 `config KSU` 依赖 `KPROBES && EXT4_FS`，
> 而该内核树默认 `CONFIG_KPROBES=n`，工作流里会显式打开。

**当前状态：构建通过（clang，SukiSU main @ v3.0.0-r1-2e2c327e）。尚未真机刷入验证，首次刷机前务必备份原 boot。**

## 4.19 兼容层（`.github/compat/`）

SukiSU main 面向 5.x+ 内核，以下文件在构建时按内核头文件探测自动应用（全部带版本守卫，对新内核无副作用）：

- `backport_misc.py`：`TWA_RESUME`→`true`（5.7-）、`vdso_clock_mode`→`vdso.clock_mode`（5.4-）、`seccomp.filter_count` 守卫 + `seccomp_filter_release`→`put_seccomp_filter`（5.11-）、`path_umount`/`path_mount`→`set_fs(KERNEL_DS)`+`ksys_umount`/`ksys_mount`（5.9-）、`task_pgrp`/`tasklist_lock` 头文件补齐
- `backport_selinux.py`：`selinux/rules.c` 改为就地修改 `selinux_state.ss` 活策略（5.0 前没有 `struct selinux_policy` 快照机制）
- `sepolicy_419.c`：整体替换 `selinux/sepolicy.c`——采用 KernelSU v0.9.5 的实现（最后一个支持 4.19 flex_array avtab 的官方版本），导出 API 与 SukiSU 完全同名同签名
- `selinux_hide_stub.c`、`seccomp_cache_stub.c`：对应特性降级为 no-op

4.19 上的功能降级：**selinux_hide 不可用**（依赖 5.x 策略快照 API）；SELinux 规则为就地修改（无事务回滚）；原始类型元数据追踪跳过。其余 SukiSU 功能（su 授权、ksud、supercall 协议、挂载命名空间、模块系统）均为完整实现。

## 构建

Actions → `build-polaris-sukisu` → Run workflow，参数：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `kernel_repo` | `https://github.com/duckyduckG/android_kernel_xiaomi_sdm845_419.git` | 内核源 |
| `kernel_branch` | `perf` | 必须是 4.19.325 |
| `sukisu_ref` | `main` | SukiSU-Ultra 的 tag/分支/提交 |
| `toolchain` | `gcc` | `gcc` 或 `clang` |

产物：

- Release `build-<run_number>` 里的 `polaris-boot-sukisu.img`（**要刷的是这个**）
- Artifacts 里的 `Image.gz`、`.config`、`build.log`

## 刷入

```bash
adb reboot bootloader
fastboot flash boot polaris-boot-sukisu.img
fastboot reboot
```

刷前务必备份原厂 boot：

```bash
adb shell su -c "dd if=/dev/block/by-name/boot of=/sdcard/boot_backup.img"   # 已有 root 时
# 或 从 ROM 包里提取 boot.img 另存
```

## 结构

```
assets/boot_header.bin   原厂 boot.img 的 header page（page=4096, header v1）
assets/ramdisk.gz        原厂 ramdisk（不动）
assets/dtbs.bin          原厂 DTB 块（14 个，6.28MB，附在 Image.gz 之后）
scripts/repack_boot.py   组装脚本：header + (Image.gz + dtbs) + ramdisk
.github/workflows/build.yml
```

## 注意

- 该机型 boot 分区 64MB，原厂 boot.img 用 0 填充到 64MB；本仓库产物是“紧凑”镜像（约 27MB），fastboot 直接写入即可。
- 内核无任何 `=m` 模块（全部内建），所以不需要关心 vermagic 匹配。
- 首次开机后装 SukiSU-Ultra 管理器 APK，内核需与管理器版本匹配。
