#!/usr/bin/env python3
"""Backport SukiSU selinux/rules.c and selinux/sepolicy.c to pre-5.0 kernels.

Pre-5.0 kernels have no struct selinux_policy / selinux_state.policy /
policy_mutex; policy state lives directly in selinux_state.ss (policydb +
sidtab + latest_granting + policy_rwlock). Instead of the dup-modify-swap
transaction, we mutate the live policydb in place under policy_rwlock.

Degraded features on 4.19:
- backup_sepolicy stays NULL (selinux_hide feature is stubbed separately)
- original-type metadata tracking is skipped

Run from the kernel tree root.
"""
import io

GUARD = "#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)"

def edit(path, replacements):
    s = io.open(path, encoding="utf-8").read()
    for name, old, new in replacements:
        assert old in s, name + " pattern drifted"
        assert s.count(old) == 1, name + " pattern not unique"
        s = s.replace(old, new, 1)
    io.open(path, "w", encoding="utf-8", newline="\n").write(s)
    print(path + " patched")

# ---------------- rules.c ----------------

prologue_apply_old = """void apply_kernelsu_rules()
{
    struct selinux_policy *pol, *old_pol;
    struct policydb *db;

    if (!getenforce()) {
        pr_info("SELinux permissive or disabled, apply rules!\\n");
    }

    mutex_lock(&selinux_state.policy_mutex);

    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));
"""
prologue_apply_new = """void apply_kernelsu_rules()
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
"""

backup_dup_old = """    backup_sepolicy = ksu_dup_sepolicy(old_pol);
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

    pol->latest_granting = old_pol->latest_granting + 1;
    if (!ksu_set_original_types(db, &old_pol->policydb, pol->latest_granting))
        pr_warn("failed to save original type metadata, use backup lookups\\n");
"""
backup_dup_new = GUARD + "\n" + backup_dup_old + """#else
    db = &selinux_state.ss->policydb;
    selinux_state.ss->latest_granting++;
#endif
"""

commit_apply_old = """    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache(pol->latest_granting);
out_unlock:
    mutex_unlock(&selinux_state.policy_mutex);
}
"""
commit_apply_new = GUARD + "\n" + commit_apply_old.rstrip("\n") + """
#else
    write_unlock(&selinux_state.ss->policy_rwlock);
    reset_avc_cache(selinux_state.ss->latest_granting);
#endif
}
"""

decl_handle_old = """    struct selinux_policy *pol, *old_pol;
    struct policydb *db;
    struct sepol_batch_cursor cursor;
"""
decl_handle_new = """#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
    struct selinux_policy *pol, *old_pol;
#endif
    struct policydb *db;
    struct sepol_batch_cursor cursor;
"""

lock_handle_old = """    if (!getenforce()) {
        pr_info("SELinux permissive or disabled when handle policy!\\n");
    }

    mutex_lock(&selinux_state.policy_mutex);

    old_pol = rcu_dereference_protected(selinux_state.policy, lockdep_is_held(&selinux_state.policy_mutex));
    pol = ksu_dup_sepolicy(old_pol);
    if (IS_ERR(pol)) {
        ret = PTR_ERR(pol);
        pr_err("ksu_dup_sepolicy err: %d\\n", ret);
        goto out_unlock;
    }
    db = &pol->policydb;
"""
lock_handle_new = """    if (!getenforce()) {
        pr_info("SELinux permissive or disabled when handle policy!\\n");
    }

#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 0, 0)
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
"""

commit_handle_old = """    pol->latest_granting = old_pol->latest_granting + 1;
    if (!ksu_advance_original_types(db, &old_pol->policydb, old_pol->latest_granting, pol->latest_granting))
        pr_warn("failed to carry original type metadata, use backup lookups\\n");

    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache(pol->latest_granting);
    ret = success_cmd_count;
    goto out_unlock;

out_drop_new_policy:
    ksu_destroy_sepolicy(pol);
out_unlock:
    mutex_unlock(&selinux_state.policy_mutex);
out_free:
"""
commit_handle_new = GUARD + "\n" + """    pol->latest_granting = old_pol->latest_granting + 1;
    if (!ksu_advance_original_types(db, &old_pol->policydb, old_pol->latest_granting, pol->latest_granting))
        pr_warn("failed to carry original type metadata, use backup lookups\\n");

    rcu_assign_pointer(selinux_state.policy, pol);
    synchronize_rcu();
    ksu_destroy_sepolicy(old_pol);

    reset_avc_cache(pol->latest_granting);
    ret = success_cmd_count;
    goto out_unlock;

out_drop_new_policy:
    ksu_destroy_sepolicy(pol);
out_unlock:
    mutex_unlock(&selinux_state.policy_mutex);
#else
    selinux_state.ss->latest_granting++;
    write_unlock(&selinux_state.ss->policy_rwlock);
    reset_avc_cache(selinux_state.ss->latest_granting);
    ret = success_cmd_count;
    goto out_unlock_419;

out_drop_new_policy:
    write_unlock(&selinux_state.ss->policy_rwlock);
    reset_avc_cache(selinux_state.ss->latest_granting);
out_unlock_419:
#endif
out_free:
"""

edit("drivers/kernelsu/selinux/rules.c", [
    ("apply prologue", prologue_apply_old, prologue_apply_new),
    ("backup+dup", backup_dup_old, backup_dup_new),
    ("apply commit", commit_apply_old, commit_apply_new),
    ("handle decls", decl_handle_old, decl_handle_new),
    ("handle lock", lock_handle_old, lock_handle_new),
    ("handle commit", commit_handle_old, commit_handle_new),
])

# ---------------- sepolicy.c ----------------
# ksu_destroy_sepolicy / ksu_dup_sepolicy are the last two functions and the
# only ones touching struct selinux_policy members.
s = io.open("drivers/kernelsu/selinux/sepolicy.c", encoding="utf-8").read()
anchor = "void ksu_destroy_sepolicy(struct selinux_policy *pol)"
assert anchor in s, "sepolicy destroy anchor drifted"
assert s.count(anchor) == 1
s = s.replace(anchor, GUARD + "\n" + anchor, 1)
s = s.rstrip("\n") + "\n#endif /* >= 5.0: struct selinux_policy */\n"
io.open("drivers/kernelsu/selinux/sepolicy.c", "w", encoding="utf-8", newline="\n").write(s)
print("drivers/kernelsu/selinux/sepolicy.c patched")
print("selinux backports applied")
