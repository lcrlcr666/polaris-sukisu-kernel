#include "feature/selinux_hide.h"

/* Pre-5.0 kernels have no struct selinux_policy snapshot (backup_sepolicy)
 * nor the security_*_with_policy() service variants, so SELinux context
 * hiding cannot work. All hooks degrade to no-ops. */
void ksu_selinux_hide_init(void)
{
}

void ksu_selinux_hide_exit(void)
{
}

void ksu_selinux_hide_drop_backup_if_unused(void)
{
}

void ksu_selinux_hide_handle_second_stage(void)
{
}

void ksu_selinux_hide_handle_post_fs_data(void)
{
}
