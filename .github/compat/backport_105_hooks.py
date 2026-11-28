#!/usr/bin/env python3
"""Backport post-4.19 kernel helpers used by KernelSU v1.0.x's core_hook.c.

Run from the kernel tree root.

Hunk 1 (always required) -- ksu_umount_mnt() calls path_umount() unguarded.
  path_umount() is a GKI-era helper, absent before 5.9; v0.9.5 guarded the
  same call behind KSU_UMOUNT and returned -ENOSYS otherwise. Keep that
  shape so module umounting degrades instead of failing the vmlinux link.

Hunk 2 (version-dependent) -- escape_to_root() spins on get_cred_rcu()
  until it returns true. That refcounted variant of get_cred() does not
  exist on 4.19. It is only present from some v1.0.x onwards, and the
  older tags already take __task_cred(current) directly, in which case
  this hunk is skipped. After patching, no get_cred_rcu may remain.

Silent skips are the failure mode worth guarding against: an unpatched
helper shows up as an undefined reference at vmlinux link time, ~20
minutes in, so every skip here is verified rather than assumed.
"""
import io
import sys

PATH = "drivers/kernelsu/core_hook.c"

OLD_UNMOUNT = """static void ksu_umount_mnt(struct path *path, int flags)
{
\tint err = path_umount(path, flags);
\tif (err) {
\t\tpr_info("umount %s failed: %d\\n", path->dentry->d_iname, err);
\t}
}
"""

NEW_UNMOUNT = """static void ksu_umount_mnt(struct path *path, int flags)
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

OLD_CRED = """\trcu_read_lock();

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

NEW_CRED = """\t/* The refcounted get_cred() variant for RCU walks is 5.x-only; the
\t * caller is the task itself, so __task_cred() is already pinned. */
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


def main():
    s = io.open(PATH, encoding="utf-8").read()

    if OLD_UNMOUNT not in s and "path_umount() needs 5.9+" in s:
        print("core_hook.c already backported, nothing to do")
        return 0

    if OLD_UNMOUNT not in s:
        print("FATAL: ksu_umount_mnt hunk did not match %s" % PATH)
        i = s.find("ksu_umount_mnt")
        print("--- context ---")
        print(s[max(0, i - 200):i + 600])
        return 1
    s = s.replace(OLD_UNMOUNT, NEW_UNMOUNT, 1)
    print("patched: ksu_umount_mnt (path_umount guard)")

    if "get_cred_rcu(" in s:
        applied = 0
        if OLD_CRED in s:
            s = s.replace(OLD_CRED, NEW_CRED, 1)
            applied += 1
        if OLD_UNLOCK in s:
            s = s.replace(OLD_UNLOCK, NEW_UNLOCK, 1)
            applied += 1
        if applied != 2 or "get_cred_rcu(" in s:
            print("FATAL: get_cred_rcu present but hunks did not fully apply "
                  "(applied=%d)" % applied)
            i = s.find("get_cred_rcu")
            print("--- context ---")
            print(s[max(0, i - 400):i + 400])
            return 1
        print("patched: escape_to_root (get_cred_rcu -> __task_cred)")
    else:
        print("skipped: escape_to_root already uses __task_cred directly "
              "in this tag")

    io.open(PATH, "w", encoding="utf-8", newline="\n").write(s)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
