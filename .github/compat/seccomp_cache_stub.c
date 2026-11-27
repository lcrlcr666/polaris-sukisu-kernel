#include "klog.h"
#include "infra/seccomp_cache.h"

/* Kernels without the seccomp action cache (< 5.4, and SECCOMP_ARCH_NATIVE_NR
 * is only visible since the 5.11 asm/seccomp.h refactor) have nothing to
 * poke here. The helpers become no-ops; the reboot-allow feature degrades
 * gracefully. */
void ksu_seccomp_clear_cache(struct seccomp_filter *filter, int nr)
{
}

void ksu_seccomp_allow_cache(struct seccomp_filter *filter, int nr)
{
}
