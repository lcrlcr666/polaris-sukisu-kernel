#!/usr/bin/env python3
"""Adapt KernelSU v1.0.x's SELinux layer to kernels < 5.0 (run from kernel tree root).

v1.0.x assumes the 5.0+ SELinux layout, where selinux_state holds a pointer to
a separately allocated struct selinux_policy:

    struct selinux_state { struct selinux_policy *policy; ... };

On 4.19 that object does not exist: selinux_state embeds struct selinux_ss
directly, and the policydb lives at selinux_state.ss->policydb.

rules.c is the only file in v1.0.x that reaches for the policydb (selinux.c only
touches enforcing/disabled, which exist in both layouts), so this is a two-hunk
patch: make the SELINUX_POLICY_INSTEAD_SELINUX_SS marker version-guarded, and
give get_policydb() the pre-5.0 branch.

A tree that already carries the guard (i.e. this script ran twice) is left alone
instead of failing.
"""
import io
import sys

PATH = "drivers/kernelsu/selinux/rules.c"

OLD_MACRO = "#define SELINUX_POLICY_INSTEAD_SELINUX_SS\n"
NEW_MACRO = (
    "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)\n"
    "#define SELINUX_POLICY_INSTEAD_SELINUX_SS\n"
    "#endif\n"
)

OLD_FN = """static struct policydb *get_policydb(void)
{
\tstruct policydb *db;
\tstruct selinux_policy *policy = rcu_dereference(selinux_state.policy);
\tdb = &policy->policydb;
\treturn db;
}
"""

NEW_FN = """static struct policydb *get_policydb(void)
{
#ifdef SELINUX_POLICY_INSTEAD_SELINUX_SS
\tstruct selinux_policy *policy = rcu_dereference(selinux_state.policy);
\treturn &policy->policydb;
#else
\treturn &selinux_state.ss->policydb;
#endif
}
"""


def main():
    s = io.open(PATH, encoding="utf-8").read()

    if NEW_FN.strip() in s:
        print("rules.c already adapted, nothing to do")
        return 0

    if OLD_MACRO not in s:
        print("FATAL: SELINUX_POLICY_INSTEAD_SELINUX_SS marker not found in %s" % PATH)
        return 1
    if OLD_FN not in s:
        print("FATAL: get_policydb() did not match the expected v1.0.x text")
        print("--- actual region ---")
        i = s.find("get_policydb")
        print(s[max(0, i - 200):i + 400])
        return 1

    s = s.replace(OLD_MACRO, NEW_MACRO, 1)
    s = s.replace(OLD_FN, NEW_FN, 1)
    io.open(PATH, "w", encoding="utf-8", newline="\n").write(s)
    print("rules.c adapted for pre-5.0 kernels (selinux_state.ss->policydb)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
