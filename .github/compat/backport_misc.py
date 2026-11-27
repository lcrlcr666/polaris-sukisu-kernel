#!/usr/bin/env python3
"""Misc SukiSU backports for pre-5.11 kernels (run from the kernel tree root).

- policy/allowlist.c: TWA_RESUME / task_work_add(notify) is 5.7+; older
  kernels take a bool notify argument. put_task_struct() needs
  linux/sched/task.h on 4.19.
- extension/cpu_spoof.c: struct clocksource.vdso_clock_mode is 5.4+; skip
  the curr_clocksource poke on older kernels.
- policy/app_profile.c: struct seccomp.filter_count is 5.11+.
"""
import io
import re

def edit(path, fn):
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

edit("drivers/kernelsu/policy/allowlist.c", fix_allowlist)
edit("drivers/kernelsu/extension/cpu_spoof.c", fix_cpu_spoof)
edit("drivers/kernelsu/policy/app_profile.c", fix_app_profile)
edit("drivers/kernelsu/supercall/dispatch.c", fix_dispatch)
edit("drivers/kernelsu/supercall/supercall.c", fix_supercall)
print("misc backports applied")
