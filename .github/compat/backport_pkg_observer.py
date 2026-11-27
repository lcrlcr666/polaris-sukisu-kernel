#!/usr/bin/env python3
"""Backport SukiSU pkg_observer.c to kernels with pre-5.2 fsnotify ops.

fsnotify_ops.handle_inode_event() only exists since 5.2. Older kernels have a
single handle_event() hook whose file_name is a plain NUL-terminated basename.

Usage: backport_pkg_observer.py <path-to-pkg_observer.c>
"""
import io
import re
import sys

p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()

# 1) Guard the 5.2+ handler so it is not an unused static on older kernels.
old_fn = re.compile(
    r"static int ksu_handle_inode_event\(struct fsnotify_mark \*mark.*?\n}\n", re.S
)
m = old_fn.search(s)
assert m, "handle_inode_event pattern drifted"
s = (
    s[: m.start()]
    + "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 2, 0)\n"
    + m.group(0)
    + "#endif\n"
    + s[m.end() :]
)

# 2) Version-split the ops struct.
old_ops = """static const struct fsnotify_ops ksu_ops = {
    .handle_inode_event = ksu_handle_inode_event,
};
"""
assert old_ops in s, "ksu_ops pattern drifted"
new_ops = """#if LINUX_VERSION_CODE < KERNEL_VERSION(5, 2, 0)
/* Pre-5.2 fsnotify: single handle_event() hook; file_name is a plain
 * NUL-terminated basename, no qstr. */
static int ksu_handle_event(struct fsnotify_group *group, struct inode *inode, u32 mask, const void *data,
                            int data_type, const unsigned char *file_name, u32 cookie,
                            struct fsnotify_iter_info *iter_info)
{
    if (!file_name)
        return 0;
    if (mask & FS_ISDIR)
        return 0;
    if (strlen(file_name) == 13 && !memcmp(file_name, "packages.list", 13)) {
        pr_info("packages.list detected: %d\\n", mask);
        ksu_defer_track_throne();
    }
    return 0;
}

static const struct fsnotify_ops ksu_ops = {
    .handle_event = ksu_handle_event,
};
#else
static const struct fsnotify_ops ksu_ops = {
    .handle_inode_event = ksu_handle_inode_event,
};
#endif
"""
s = s.replace(old_ops, new_ops, 1)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("pkg_observer.c backport applied")
