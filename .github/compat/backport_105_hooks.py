#!/usr/bin/env python3
"""Backport two post-4.19 kernel helpers used by KernelSU v1.0.x's core_hook.c.

Run from the kernel tree root (so the path below resolves).

1. escape_to_root() spins on get_cred_rcu() until it returns true. That helper
   does not exist on 4.19 -- it is a later refcounted variant of get_cred()
   meant for RCU-walk callers. __task_cred(current) needs no such dance: the
   task is the caller itself and is pinned for the duration of the call.

2. ksu_umount_mnt() calls path_umount() unconditionally. path_umount() is a
   GKI-era helper and is not exported before 5.9; v0.9.5 guarded the same call
   with the KSU_UMOUNT escape hatch and returned -ENOSYS otherwise. Keep that
   shape so the module-umount feature degrades instead of failing the link.

Both hunks are idempotent and report drift loudly instead of silently
skipping, because a silent skip here surfaces as an undefined reference 20
minutes later at vmlinux link time.
"""
import io
import sys

PATH = "drivers/kernelsu/core_hook.c"

OLD_CRED = """\tstruct cred *cred;

\trcu_read_lock();

\tdo {
\t\tcred = (struct cred *)__task_cred((current));
\t\tBUG_ON(!cred);
\t} while (!get_cred_rcu(cred));

\tif (cred->euid.val == 0) {
\t\tpr_warn("Already root, don't escape!\\n");
\t\trcu_read_unlock();
\t\treturn;
\t}
"""

NEW_CRED = """\tstruct cred *cred;

\t/* get_cred_rcu() does not exist before 5.x; the caller is the task
\t * itself, so __task_cred() is already pinned here. */
\tcred = (struct cred *)__task_cred((current));
\tBUG_ON(!cred);

\tif (cred->euid.val == 0) {
\t\tpr_warn("Already root, don't escape!\\n");
\t\treturn;
\t}
"""

OLD_UNLOCK = """\tsetup_groups(profile, cred);

\trcu_read_unlock();
"""

NEW_UNLOCK = """\tsetup_groups(profile, cred);
"""

OLD_UMOUNT = """static void ksu_umount_mnt(struct path *path, int flags)
{
\tint err = path_umount(path, flags);
\tif (err) {
\t\tpr_info("umount %s failed: %d\\n", path->dentry->d_iname, err);
\t}
}
"""

NEW_UMOUNT = """static void ksu_umount_mnt(struct path *path, int flags)
{
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 9, 0) || defined(KSU_UMOUNT)
\tint err = path_umount(path, flags);
\tif (err) {
\t\tpr_info("umount %s failed: %d\\n", path->dentry->d_iname, err);
\t}
#else
\t/* path_umount() is a GKI-era helper and is not available before 5.9;
\t * skip rather than fail the link (v0.9.5 behaved the same way). */
\tpr_info("umount %s skipped: path_umount() needs 5.9+\\n",
\t\tpath->dentry->d_iname);
#endif
}
"""

HUNKS = [
    ("escape_to_root cred loop", OLD_CRED, NEW_CRED),
    ("escape_to_root rcu unlock", OLD_UNLOCK, NEW_UNLOCK),
    ("ksu_umount_mnt", OLD_UMOUNT, NEW_UMOUNT),
]


def main():
    s = io.open(PATH, encoding="utf-8").read()

    if "skipped: path_umount() needs 5.9+" in s:
        print("core_hook.c already backported, nothing to do")
        return 0

    for name, old, new in HUNKS:
        if old not in s:
            print("FATAL: hunk %r did not match %s" % (name, PATH))
            key = old.strip().split("\n")[0]
            i = s.find(key[:40])
            print("--- context around %r ---" % key[:40])
            print(s[max(0, i - 150):i + 500])
            return 1
        s = s.replace(old, new, 1)
        print("patched: %s" % name)

    io.open(PATH, "w", encoding="utf-8", newline="\n").write(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
