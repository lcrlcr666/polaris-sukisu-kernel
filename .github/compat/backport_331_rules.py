#!/usr/bin/env python3
"""Adapt KernelSU v3.3.1 selinux/rules.c to pre-5.0 kernels (4.19).

Pre-5.0 has no struct selinux_policy, selinux_state.policy or
policy_mutex: policy state lives in selinux_state.ss (policydb + sidtab +
latest_granting + policy_rwlock). v3.3.1's dup-modify-swap transaction
(ksu_dup_sepolicy + rcu_assign_pointer + synchronize_rcu) is therefore
replaced with in-place mutation of the live policydb under policy_rwlock.

Degraded on 4.19 (deliberate):
- backup_sepolicy stays NULL, so SELinux-hide cannot roll back a policy
- original-type metadata tracking does not exist in this tree (5.0+ only)

Labels are defined exactly once and remain valid in both branches: on
4.19 the success path jumps straight to out_free, so it never falls
through a 5.0-only label.

Run from the kernel tree root.
"""
import io
import sys

PATH = "drivers/kernelsu/selinux/rules.c"
GUARD = "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)"

# ---- 1. apply_kernelsu_rules: decls + lock + dup -------------------------
APPLY_HEAD_OLD = '''void apply_kernelsu_rules()
{
    struct selinux_policy *pol, *old_pol;
    struct policydb *db;

    if (!getenforce()) {
        pr_info("SELinux permissive or disabled, apply rules!\\n");
    }

    mutex_lock(&selinux_state.policy_mutex);

    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));
'''

APPLY_HEAD_NEW = '''void apply_kernelsu_rules()
{
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    struct selinux_policy *pol, *old_pol;
#endif
    struct policydb *db;

    if (!getenforce()) {
        pr_info("SELinux permissive or disabled, apply rules!\\n");
    }

#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    mutex_lock(&selinux_state.policy_mutex);

    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));
#else
    write_lock(&selinux_state.ss->policy_rwlock);
#endif
'''

# ---- 2. apply_kernelsu_rules: backup + dup --------------------------------
APPLY_DUP_OLD = '''    backup_sepolicy = ksu_dup_sepolicy(old_pol);
    if (IS_ERR(backup_sepolicy)) {
        pr_err("failed to create backup sepolicy: %ld\\n", PTR_ERR(backup_sepolicy));
        backup_sepolicy = NULL;
    } else {
        backup_sepolicy->sidtab = kzalloc(sizeof(*backup_sepolicy->sidtab), GFP_KERNEL);
        if (!backup_sepolicy->sidtab) {
            pr_err("failed to alloc backup sidtab\\n");
            ksu_destroy_sepolicy(backup_sepolicy);
            backup_sepolicy = NULL;
        } else {
            int ret = policydb_load_isids(&backup_sepolicy->policydb, backup_sepolicy->sidtab);
            if (ret) {
                pr_err("failed to load isids for backup sepolicy: %d!\\n", ret);
                kfree(backup_sepolicy->sidtab);
                ksu_destroy_sepolicy(backup_sepolicy);
                backup_sepolicy = NULL;
            } else {
                pr_info("backup sepolicy success! latest_granting=%d\\n", backup_sepolicy->latest_granting);
            }
        }
    }
    pol = ksu_dup_sepolicy(old_pol);
    if (IS_ERR(pol)) {
        pr_err("failed to dup selinux_policy: %ld\\n", PTR_ERR(pol));
        goto out_unlock;
    }

    db = &pol->policydb;
'''

APPLY_DUP_NEW = GUARD + "\n" + APPLY_DUP_OLD + '''#else
    db = &selinux_state.ss->policydb;
    selinux_state.ss->latest_granting++;
#endif
'''

# ---- 3. apply_kernelsu_rules: commit --------------------------------------
APPLY_COMMIT_OLD = '''    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache();
out_unlock:
    mutex_unlock(&selinux_state.policy_mutex);
}
'''

APPLY_COMMIT_NEW = GUARD + "\n" + '''    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache();
out_unlock:
    mutex_unlock(&selinux_state.policy_mutex);
#else
    write_unlock(&selinux_state.ss->policy_rwlock);
    reset_avc_cache();
#endif
}
'''

# ---- 4. handle_sepolicy: decls + lock + dup --------------------------------
HANDLE_HEAD_OLD = '''int handle_sepolicy(void __user *user_data, u64 data_len)
{
    struct selinux_policy *pol, *old_pol;
    struct policydb *db;
    struct sepol_batch_cursor cursor;
'''

HANDLE_HEAD_NEW = '''int handle_sepolicy(void __user *user_data, u64 data_len)
{
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    struct selinux_policy *pol, *old_pol;
#endif
    struct policydb *db;
    struct sepol_batch_cursor cursor;
'''

HANDLE_LOCK_OLD = '''    mutex_lock(&selinux_state.policy_mutex);

    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));
    pol = ksu_dup_sepolicy(old_pol);
    if (IS_ERR(pol)) {
        ret = PTR_ERR(pol);
        pr_err("ksu_dup_sepolicy err: %d\\n", ret);
        goto out_unlock;
    }
    db = &pol->policydb;
'''

HANDLE_LOCK_NEW = '''#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    mutex_lock(&selinux_state.policy_mutex);

    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));
    pol = ksu_dup_sepolicy(old_pol);
    if (IS_ERR(pol)) {
        ret = PTR_ERR(pol);
        pr_err("ksu_dup_sepolicy err: %d\\n", ret);
        goto out_unlock;
    }
    db = &pol->policydb;
#else
    write_lock(&selinux_state.ss->policy_rwlock);
    db = &selinux_state.ss->policydb;
#endif
'''

# ---- 5. handle_sepolicy: commit -------------------------------------------
HANDLE_COMMIT_OLD = '''    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache();
    ret = success_cmd_count;
    goto out_unlock;

out_drop_new_policy:
    ksu_destroy_sepolicy(pol);
out_unlock:
    mutex_unlock(&selinux_state.policy_mutex);
out_free:
'''

HANDLE_COMMIT_NEW = GUARD + "\n" + '''    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache();
    ret = success_cmd_count;
    goto out_unlock;
#else
    selinux_state.ss->latest_granting++;
    write_unlock(&selinux_state.ss->policy_rwlock);
    reset_avc_cache();
    ret = success_cmd_count;
    goto out_free;
#endif

out_drop_new_policy:
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    ksu_destroy_sepolicy(pol);
#else
    write_unlock(&selinux_state.ss->policy_rwlock);
    reset_avc_cache();
#endif
out_unlock:
#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    mutex_unlock(&selinux_state.policy_mutex);
#endif
out_free:
'''

HUNKS = [
    ("apply head", APPLY_HEAD_OLD, APPLY_HEAD_NEW),
    ("apply backup+dup", APPLY_DUP_OLD, APPLY_DUP_NEW),
    ("apply commit", APPLY_COMMIT_OLD, APPLY_COMMIT_NEW),
    ("handle head", HANDLE_HEAD_OLD, HANDLE_HEAD_NEW),
    ("handle lock", HANDLE_LOCK_OLD, HANDLE_LOCK_NEW),
    ("handle commit", HANDLE_COMMIT_OLD, HANDLE_COMMIT_NEW),
]

# `struct selinux_policy` itself does not exist before 5.0, so every
# declaration of it must be guarded, not just the ones inside functions.
# selinux_hide.c is replaced by a stub and sepolicy.c by the 4.19
# implementation, which leaves the global definition plus two headers.
TYPE_GUARD = "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)"

RULES_GLOBAL_OLD = "struct selinux_policy *backup_sepolicy;\n"
RULES_GLOBAL_NEW = (TYPE_GUARD + "\nstruct selinux_policy *backup_sepolicy;\n#endif\n")

KSU_H_OLD = "extern struct selinux_policy *backup_sepolicy;\n"
KSU_H_NEW = ("#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)\n"
             "extern struct selinux_policy *backup_sepolicy;\n#endif\n")

SEPOLICY_H_OLD = """struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol);

void ksu_destroy_sepolicy(struct selinux_policy *orig);
"""
SEPOLICY_H_NEW = ("#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)\n"
                  "struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol);\n"
                  "\nvoid ksu_destroy_sepolicy(struct selinux_policy *orig);\n#endif\n")

HEADER_EDITS = [
    ("drivers/kernelsu/include/ksu.h",
     "extern struct selinux_policy *backup_sepolicy;\n",
     "#include <linux/version.h>\n"
     "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)\n"
     "extern struct selinux_policy *backup_sepolicy;\n#endif\n"),
    ("drivers/kernelsu/selinux/sepolicy.h",
     SEPOLICY_H_OLD,
     "#include <linux/version.h>\n"
     "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)\n"
     "struct selinux_policy *ksu_dup_sepolicy(struct selinux_policy *old_pol);\n"
     "\nvoid ksu_destroy_sepolicy(struct selinux_policy *orig);\n#endif\n"),
]


def patch_file(path, old, new, name):
    s = io.open(path, encoding="utf-8").read()
    # `new` embeds `old`, so test for the patched form first or a second
    # run would wrap the declaration in another guard.
    if new in s:
        print("already patched: %s" % name)
        return True
    if s.count(old) != 1:
        print("FATAL: %r matched %d times in %s (expected 1)"
              % (name, s.count(old), path))
        return False
    io.open(path, "w", encoding="utf-8", newline="\n").write(s.replace(old, new, 1))
    print("patched: %s" % name)
    return True


def main():
    ok = True
    s = io.open(PATH, encoding="utf-8").read()

    if s.count("selinux_state.ss->policy_rwlock") >= 3:
        print("rules.c already adapted for 4.19")
    else:
        for name, old, new in HUNKS:
            n = s.count(old)
            if n != 1:
                print("FATAL: hunk %r matched %d times in %s (expected 1)"
                      % (name, n, PATH))
                return 1
            s = s.replace(old, new, 1)
            print("patched: %s" % name)
        io.open(PATH, "w", encoding="utf-8", newline="\n").write(s)
        print("rules.c adapted: in-place policydb mutation under policy_rwlock")

    ok = patch_file(PATH, RULES_GLOBAL_OLD, RULES_GLOBAL_NEW,
                    "rules.c backup_sepolicy decl") and ok
    for path, old, new in HEADER_EDITS:
        ok = patch_file(path, old, new, path + " selinux_policy decls") and ok

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
