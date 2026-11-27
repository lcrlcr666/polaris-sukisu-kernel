#!/usr/bin/env python3
"""Backport SukiSU file_wrapper.c to kernels without f_op->remap_file_range.

Guards f_op->iopoll (5.1+) and f_op->remap_file_range (5.5+) with
LINUX_VERSION_CODE checks and provides the pre-5.5 clone_file_range /
dedupe_file_range pair. The inserted guards are compile-time checks, so the
result stays correct on newer kernels too.

Usage: backport_file_wrapper.py <path-to-file_wrapper.c>
"""
import io
import re
import sys

p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()

# 1) iopoll wrapper function: only available since 5.1
old = "#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 1, 0)\nstatic int ksu_wrapper_iopoll"
assert old in s, "iopoll guard pattern drifted"
s = s.replace(old, "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n" + old, 1)

old = "    return orig->f_op->iopoll(kiocb, spin);\n}\n#endif\n"
assert old in s, "iopoll block end pattern drifted"
s = s.replace(old, old + "#endif /* >= 5.1: f_op->iopoll */\n", 1)

old = "    p->ops.iopoll = fp->f_op->iopoll ? ksu_wrapper_iopoll : NULL;\n"
assert old in s, "iopoll assignment pattern drifted"
s = s.replace(old, "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 1, 0)\n" + old + "#endif\n", 1)

# 2) remap_file_range: only since 5.5; older kernels use clone/dedupe pair
pat = re.compile(r"// no REMAP_FILE_DEDUP.*?\n}\n", re.S)
m = pat.search(s)
assert m, "remap_file_range function pattern drifted"
new_fn = """#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 5, 0)
// no REMAP_FILE_DEDUP: use file_in
// REMAP_FILE_DEDUP: use file_out
static loff_t ksu_wrapper_remap_file_range(struct file *file_in, loff_t pos_in, struct file *file_out, loff_t pos_out,
                                           loff_t len, unsigned int remap_flags)
{
    if (remap_flags & REMAP_FILE_DEDUP) {
        struct ksu_file_wrapper *data = file_out->private_data;
        struct file *orig = data->orig;
        return orig->f_op->remap_file_range(file_in, pos_in, orig, pos_out, len, remap_flags);
    } else {
        struct ksu_file_wrapper *data = file_in->private_data;
        struct file *orig = data->orig;
        return orig->f_op->remap_file_range(orig, pos_in, file_out, pos_out, len, remap_flags);
    }
}
#else
static loff_t ksu_wrapper_clone_file_range(struct file *file_in, loff_t pos_in, struct file *file_out, loff_t pos_out,
                                           u64 len)
{
    struct ksu_file_wrapper *data = file_in->private_data;
    struct file *orig = data->orig;
    return orig->f_op->clone_file_range(orig, pos_in, file_out, pos_out, len);
}

static int ksu_wrapper_dedupe_file_range(struct file *file_in, loff_t pos_in, struct file *file_out, loff_t pos_out,
                                         u64 len)
{
    struct ksu_file_wrapper *data = file_out->private_data;
    struct file *orig = data->orig;
    return orig->f_op->dedupe_file_range(file_in, pos_in, orig, pos_out, len);
}
#endif
"""
s = s[: m.start()] + new_fn + s[m.end() :]

old = "    p->ops.remap_file_range = fp->f_op->remap_file_range ? ksu_wrapper_remap_file_range : NULL;\n"
assert old in s, "remap assignment pattern drifted"
new = """#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 5, 0)
    p->ops.remap_file_range = fp->f_op->remap_file_range ? ksu_wrapper_remap_file_range : NULL;
#else
    p->ops.clone_file_range = fp->f_op->clone_file_range ? ksu_wrapper_clone_file_range : NULL;
    p->ops.dedupe_file_range = fp->f_op->dedupe_file_range ? ksu_wrapper_dedupe_file_range : NULL;
#endif
"""
s = s.replace(old, new, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("file_wrapper.c backport applied")
