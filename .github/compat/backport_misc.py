#!/usr/bin/env python3
"""Misc KernelSU backports for pre-5.11 kernels (run from the kernel tree root).

Used by both the SukiSU-Ultra and the official KernelSU trees, so every patch
target is optional: layouts differ between the two projects (SukiSU has
extension/cpu_spoof.c, official has no such file) and a missing file is
skipped rather than fatal. A file that exists but whose pattern drifted is
still an error, because that means upstream changed and the backport needs
review.

- policy/allowlist.c: TWA_RESUME / task_work_add(notify) is 5.7+; older
  kernels take a bool notify argument. put_task_struct() needs
  linux/sched/task.h on 4.19.
- extension/cpu_spoof.c: struct clocksource.vdso_clock_mode is 5.4+; skip
  the curr_clocksource poke on older kernels.
- policy/app_profile.c: struct seccomp.filter_count is 5.11+.
"""
import io
import os
import re


def edit(path, fn):
    if not os.path.exists(path):
        print("%s absent in this tree, skipping" % path)
        return
    s = io.open(path, encoding="utf-8").read()
    s = fn(s)
    io.open(path, "w", encoding="utf-8", newline="\n").write(s)
    print(path + " patched")

def fix_allowlist(s):
    old = "#include <linux/task_work.h>"
    assert old in s, "allowlist include pattern drifted"
    s = s.replace(old, old + "\n#include <linux/sched/task.h>", 1)

    old = "    if (task_work_add(tsk, cb, TWA_RESUME)) {"
    assert old in s, "allowlist task_work_add pattern drifted"
    new = ("#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 7, 0)\n"
           "    if (task_work_add(tsk, cb, TWA_RESUME)) {\n"
           "#else\n"
           "    if (task_work_add(tsk, cb, true)) {\n"
           "#endif")
    return s.replace(old, new, 1)

def fix_cpu_spoof(s):
    old = """                {
                    struct clocksource **curr_cs_ptr =
                        (struct clocksource **)find_kernel_symbol_exact(
                            "curr_clocksource");
                    if (curr_cs_ptr && *curr_cs_ptr) {
                        (*curr_cs_ptr)->vdso_clock_mode =
                            VDSO_CLOCKMODE_ARCHTIMER;
                    } else {
                        pr_warn("ksu: set_spoof_cpu failed to resolve 'curr_clocksource'\\n");
                        ++missing;
                    }
                }
"""
    assert old in s, "cpu_spoof curr_clocksource pattern drifted"
    new = "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 4, 0)\n" + old + "#endif\n"
    return s.replace(old, new, 1)

def fix_app_profile(s):
    old = "    atomic_set(&current->seccomp.filter_count, 0);\n"
    assert old in s, "app_profile filter_count pattern drifted"
    new = ("#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 11, 0)\n"
           + old
           + "#endif\n")
    return s.replace(old, new, 1)

def fix_dispatch(s):
    # task_pgrp()/task_session() are declared in linux/sched/signal.h on 4.19
    old = "#include <linux/cred.h>"
    assert old in s, "dispatch include pattern drifted"
    return s.replace(old, old + "\n#include <linux/sched/signal.h>", 1)

def fix_supercall(s):
    old = "        if (task_work_add(current, &tw->cb, TWA_RESUME)) {"
    assert old in s, "supercall task_work_add pattern drifted"
    new = ("#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 7, 0)\n"
           "        if (task_work_add(current, &tw->cb, TWA_RESUME)) {\n"
           "#else\n"
           "        if (task_work_add(current, &tw->cb, true)) {\n"
           "#endif")
    return s.replace(old, new, 1)

def fix_kernel_umount(s):
    # path_umount() is exported since 5.9 and its 4.19 innards (do_umount)
    # are static; the only linkable entry point is ksys_umount() which takes
    # a __user string, so route through set_fs(KERNEL_DS).
    old = """extern int path_umount(struct path *path, int flags);

static void ksu_umount_mnt(const char *mnt, struct path *path, int flags)
{
    int err = path_umount(path, flags);
    if (err) {
        pr_info("umount %s failed: %d\\n", mnt, err);
    }
}
"""
    assert old in s, "kernel_umount pattern drifted"
    new = """#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0)
extern int path_umount(struct path *path, int flags);
#else
#include <linux/syscalls.h>
#include <linux/uaccess.h>
#endif

static void ksu_umount_mnt(const char *mnt, struct path *path, int flags)
{
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0)
    int err = path_umount(path, flags);
#else
    mm_segment_t old_fs = get_fs();
    int err;
    set_fs(KERNEL_DS);
    err = ksys_umount((char __user *)mnt, flags);
    set_fs(old_fs);
#endif
    if (err) {
        pr_info("umount %s failed: %d\\n", mnt, err);
    }
}
"""
    return s.replace(old, new, 1)

def fix_su_mount_ns(s):
    # path_mount() is 5.9+; on 4.19 the namespace.c helpers it wraps are all
    # static, so do the same propagation remount via ksys_mount("/", ...).
    old = """    // make root mount private
    struct path root_path;
    get_fs_root(current->fs, &root_path);
    int pm_ret = path_mount(NULL, &root_path, NULL, MS_PRIVATE | MS_REC, NULL);
    path_put(&root_path);
"""
    assert old in s, "su_mount_ns pattern drifted"
    new = """    // make root mount private
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0)
    struct path root_path;
    get_fs_root(current->fs, &root_path);
    int pm_ret = path_mount(NULL, &root_path, NULL, MS_PRIVATE | MS_REC, NULL);
    path_put(&root_path);
#else
    mm_segment_t old_fs = get_fs();
    int pm_ret;
    set_fs(KERNEL_DS);
    pm_ret = ksys_mount(NULL, (char __user *)"/", NULL, MS_PRIVATE | MS_REC, NULL);
    set_fs(old_fs);
#endif
"""
    s = s.replace(old, new, 1)
    old = "extern int path_mount(const char *dev_name, struct path *path, const char *type_page, unsigned long flags,"
    assert old in s, "su_mount_ns extern pattern drifted"
    s = s.replace(old, "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0)\n" + old, 1)
    # close the guard after the extern declaration (it ends with 'void *data_page);')
    old2 = "                      void *data_page);"
    assert old2 in s, "su_mount_ns extern end pattern drifted"
    s = s.replace(old2, old2 + "\n#else\n#include <linux/syscalls.h>\n#include <linux/uaccess.h>\n#endif", 1)
    return s

def fix_app_profile_seccomp(s):
    # 4.19 calls it put_seccomp_filter(); seccomp_filter_release() is newer.
    assert "seccomp_filter_release" in s, "app_profile seccomp pattern drifted"
    return s.replace("seccomp_filter_release", "put_seccomp_filter")

def fix_pkg_observer(s):
    # task_work_add() took a bool notify before 5.7 (TWA_RESUME is 5.7+).
    # The allowlist and supercall sites are wrapped in fix_* above; this is
    # the third call site and it uses the negated form.
    old = "            if (!task_work_add(current, cb, TWA_RESUME))"
    if "task_work_add(current, cb, true)" in s:
        return s
    assert old in s, "pkg_observer task_work_add pattern drifted"
    new = ("#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 7, 0)\n"
           "            if (!task_work_add(current, cb, TWA_RESUME))\n"
           "#else\n"
           "            if (!task_work_add(current, cb, true))\n"
           "#endif")
    return s.replace(old, new, 1)

edit("drivers/kernelsu/policy/allowlist.c", fix_allowlist)
edit("drivers/kernelsu/extension/cpu_spoof.c", fix_cpu_spoof)
edit("drivers/kernelsu/policy/app_profile.c", fix_app_profile)
edit("drivers/kernelsu/policy/app_profile.c", fix_app_profile_seccomp)
edit("drivers/kernelsu/supercall/dispatch.c", fix_dispatch)
edit("drivers/kernelsu/supercall/supercall.c", fix_supercall)
edit("drivers/kernelsu/feature/kernel_umount.c", fix_kernel_umount)
edit("drivers/kernelsu/infra/su_mount_ns.c", fix_su_mount_ns)
edit("drivers/kernelsu/manager/pkg_observer.c", fix_pkg_observer)
print("misc backports applied")
