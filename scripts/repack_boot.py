#!/usr/bin/env python3
"""Repack a polaris boot.img with a freshly built Image.gz.

The stock boot.img for polaris (4.19, header v1) stores the kernel as
    <gzip stream> + <appended DTB block>
so we rebuild the kernel field as new_Image.gz + original DTB block and keep
the original header, ramdisk and command line untouched.
"""
import argparse
import hashlib
import os
import struct
import sys

MAGIC = b"ANDROID!"


def pad_to(data: bytes, page: int) -> bytes:
    return data + b"\x00" * ((page - len(data) % page) % page)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True, help="newly built Image.gz")
    ap.add_argument("--out", default="polaris-boot-sukisu.img")
    ap.add_argument("--assets", default="assets")
    args = ap.parse_args()

    hdr_path = os.path.join(args.assets, "boot_header.bin")
    ramdisk_path = os.path.join(args.assets, "ramdisk.gz")
    dtb_path = os.path.join(args.assets, "dtbs.bin")

    with open(hdr_path, "rb") as f:
        hdr_raw = f.read()
    if hdr_raw[:8] != MAGIC:
        print("error: assets/boot_header.bin has no ANDROID! magic", file=sys.stderr)
        return 1

    page = struct.unpack_from("<I", hdr_raw, 36)[0]
    hver = struct.unpack_from("<I", hdr_raw, 40)[0]
    osver = struct.unpack_from("<I", hdr_raw, 44)[0]
    if page not in (2048, 4096, 8192, 16384):
        print(f"error: unexpected page size {page}", file=sys.stderr)
        return 1

    kernel = open(args.kernel, "rb").read()
    ramdisk = open(ramdisk_path, "rb").read()
    dtbs = open(dtb_path, "rb").read()

    if kernel[:2] != b"\x1f\x8b":
        print("error: --kernel does not look like a gzip stream", file=sys.stderr)
        return 1

    kernel_field = kernel + dtbs

    hdr = bytearray(hdr_raw[:page].ljust(page, b"\x00"))
    struct.pack_into("<I", hdr, 8, len(kernel_field))    # kernel_size
    struct.pack_into("<I", hdr, 16, len(ramdisk))        # ramdisk_size
    struct.pack_into("<I", hdr, 24, 0)                   # second_size
    struct.pack_into("<I", hdr, 1608, 0)                 # recovery_dtbo_size (v1)
    struct.pack_into("<Q", hdr, 1612, 0)                 # recovery_dtbo_offset
    struct.pack_into("<I", hdr, 1620, page)              # header_size

    # mkbootimg-compatible id hash
    sha = hashlib.sha1()
    sha.update(kernel_field)
    sha.update(ramdisk)
    sha.update(struct.pack("<I", 0))                     # second_size
    if hver >= 1:
        sha.update(struct.pack("<I", osver))
    sha.update(struct.pack("<I", hver))
    hdr[576:584] = sha.digest()[:8]

    out = bytes(hdr) + pad_to(kernel_field, page) + pad_to(ramdisk, page)

    with open(args.out, "wb") as f:
        f.write(out)

    print(
        "wrote %s (%d bytes): kernel %d + dtb %d, ramdisk %d, page %d, header v%d"
        % (args.out, len(out), len(kernel), len(dtbs), len(ramdisk), page, hver)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
