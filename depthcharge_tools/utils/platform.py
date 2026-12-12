#! /usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later

# depthcharge-tools platform utilities
# Copyright (C) 2020-2022 Alper Nebi Yasak <alpernebiyasak@gmail.com>
# See COPYRIGHT and LICENSE files for full copyright information.

import collections
import glob
import platform
import re
import tempfile

from pathlib import Path

from depthcharge_tools.utils.pathlib import (
    decompress,
    guess_filetype,
    relresolve,
    relglob,
)
from depthcharge_tools.utils.string import (
    kernel_cmdline_split,
)
from depthcharge_tools.utils.subprocess import (
    crossystem,
)


def dt_compatibles():
    dt_model = Path("/proc/device-tree/compatible")
    if dt_model.exists():
        return dt_model.read_text().strip("\x00").split("\x00")


def dt_model():
    dt_model = Path("/proc/device-tree/model")
    if dt_model.exists():
        return dt_model.read_text().strip("\x00")


def cros_hwid():
    hwid_file = Path("/proc/device-tree/firmware/chromeos/hardware-id")
    if hwid_file.exists():
        return hwid_file.read_text().strip("\x00")

    for hwid_file in Path("/sys/bus/platform/devices").glob("GGL0001:*/HWID"):
        if hwid_file.exists():
            return hwid_file.read_text().strip()

    # Try crossystem as a last resort
    try:
        return crossystem.hwid()
    except:
        pass


def cros_fwid():
    fwid_file = Path("/proc/device-tree/firmware/chromeos/firmware-version")
    if fwid_file.exists():
        return fwid_file.read_text().strip("\x00")

    for fwid_file in Path("/sys/bus/platform/devices").glob("GGL0001:*/FWID"):
        if fwid_file.exists():
            return fwid_file.read_text().strip()

    # Try crossystem as a last resort
    try:
        return crossystem.fwid()
    except:
        pass


def os_release(root=None):
    os_release = {}

    if root is None:
        root = "/"
    root = Path(root).resolve()
    rootglob = lambda p: relglob(root, p, root=root)

    for f in (
        *rootglob("etc/os-release"),
        *rootglob("usr/lib/os-release"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue

        for line in fr.read_text().splitlines():
            lhs, _, rhs = line.partition("=")
            os_release[lhs] = rhs.strip('\'"')
        break

    return os_release


def kernel_cmdline(root=None):
    cmdline = ""

    if root is None:
        root = "/"
    root = Path(root).resolve()
    rootglob = lambda p: relglob(root, p, root=root)

    for f in (
        *rootglob("etc/kernel/cmdline"),
        *rootglob("usr/lib/kernel/cmdline"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue

        cmdline = fr.read_text().rstrip("\n")
        break

    return kernel_cmdline_split(cmdline)


def proc_cmdline():
    cmdline = ""

    cmdline_f = Path("/proc/cmdline")
    if cmdline_f.exists():
        cmdline = cmdline_f.read_text().rstrip("\n")

    return kernel_cmdline_split(cmdline)


def proc_bootconfig():
    bootconfig = {}

    bootconfig_f = Path("/proc/bootconfig")
    if bootconfig_f.exists():
        text = bootconfig_f.read_text()
        for line in text.splitlines():
            lhs, sep, rhs = line.partition("=")
            lhs = lhs.strip()
            rhs = rhs.strip().strip('"')
            bootconfig[lhs] = rhs

    return bootconfig


def is_cros_boot():
    dt_cros_firmware = Path("/proc/device-tree/firmware/chromeos")
    if dt_cros_firmware.is_dir():
        return True

    # Chrome OS firmware injects this into the kernel cmdline.
    if "cros_secure" in proc_cmdline():
        return True

    return False


def is_cros_libreboot():
    fwid = cros_fwid()
    if fwid is None:
        return False

    return fwid.lower().startswith("libreboot")


def root_requires_initramfs(root):
    x = "[0-9a-fA-F]"
    uuid = "{x}{{8}}-{x}{{4}}-{x}{{4}}-{x}{{4}}-{x}{{12}}".format(x=x)
    ntsig = "{x}{{8}}-{x}{{2}}".format(x=x)

    # Depthcharge replaces %U with an uuid, so we can use that as well.
    uuid = "({}|%U)".format(uuid)

    # Tries to validate the root=* kernel cmdline parameter.
    # See init/do_mounts.c in Linux tree.
    for pat in (
        "[0-9a-fA-F]{4}",
        "/dev/nfs",
        "/dev/[0-9a-zA-Z]+",
        "/dev/[0-9a-zA-Z]+[0-9]+",
        "/dev/[0-9a-zA-Z]+p[0-9]+",
        "PARTUUID=({uuid}|{ntsig})".format(uuid=uuid, ntsig=ntsig),
        "PARTUUID=({uuid}|{ntsig})/PARTNROFF=[0-9]+".format(
            uuid=uuid, ntsig=ntsig,
        ),
        "[0-9]+:[0-9]+",
        "PARTLABEL=.+",
        "/dev/cifs",
    ):
        if re.fullmatch(pat, root):
            return False

    return True


def vboot_keys(*keydirs, system=True, root=None):
    if len(keydirs) == 0 or system:
        if root is None:
            root = "/"
        root = Path(root).resolve()

        keydirs = (
            *keydirs,
            root / "etc" / "depthcharge-tools",
            root / "usr" / "share" / "vboot" / "devkeys",
            root / "usr" / "local" / "share" / "vboot" / "devkeys",
        )

    for keydir in keydirs:
        keydir = Path(keydir)
        if not keydir.is_dir():
            continue

        keyblock = keydir / "kernel.keyblock"
        signprivate = keydir / "kernel_data_key.vbprivk"
        signpubkey = keydir / "kernel_subkey.vbpubk"

        if not keyblock.exists():
            keyblock = None
        if not signprivate.exists():
            signprivate = None
        if not signpubkey.exists():
            signpubkey = None

        if keyblock or signprivate or signpubkey:
            return keydir, keyblock, signprivate, signpubkey

    return None, None, None, None


def cpu_microcode(boot=None):
    microcode = []

    for f in (
        *boot.glob("amd-ucode.img"),
        *boot.glob("amd-uc.img"),
    ):
        if f.is_file():
            microcode.append(f)
            break

    for f in (
        *boot.glob("intel-ucode.img"),
        *boot.glob("intel-uc.img"),
    ):
        if f.is_file():
            microcode.append(f)
            break

    if not microcode:
        for f in (
            *boot.glob("early_ucode.cpio"),
            *boot.glob("microcode.cpio"),
        ):
            if f.is_file():
                microcode.append(f)
                break

    return microcode


def installed_kernels(root=None, boot=None):
    kernels = {}
    initrds = {}
    fdtdirs = {}

    if root is None:
        root = "/"
    root = Path(root).resolve()
    rootglob = lambda p: relglob(root, p, root=root)

    if boot is None:
        boot = root / "boot"
    boot = Path(boot).resolve()
    bootglob = lambda p: relglob(boot, p, root=root)

    for f in (
        *rootglob("lib/modules/*/vmlinuz-dtbloader.efi"),
        *rootglob("lib/modules/*/vmlinuz.efi"),
        *rootglob("lib/modules/*/vmlinuz"),
        *rootglob("lib/modules/*/vmlinux"),
        *rootglob("lib/modules/*/Image"),
        *rootglob("lib/modules/*/zImage"),
        *rootglob("lib/modules/*/bzImage"),
        *rootglob("usr/lib/modules/*/vmlinuz"),
        *rootglob("usr/lib/modules/*/vmlinux"),
        *rootglob("usr/lib/modules/*/Image"),
        *rootglob("usr/lib/modules/*/zImage"),
        *rootglob("usr/lib/modules/*/bzImage"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue
        release = f.parent.name
        kernels[release] = fr

    for f in (
        *boot.glob("vmlinuz-*"),
        *boot.glob("vmlinux-*"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue
        _, _, release = f.name.partition("-")
        kernels[release] = fr

    for f in (
        *bootglob("vmlinuz"),
        *bootglob("vmlinux"),
        *rootglob("vmlinuz"),
        *rootglob("vmlinux"),
        *bootglob("Image"),
        *bootglob("zImage"),
        *bootglob("bzImage"),
        *rootglob("nix/var/nix/profiles/system/kernel"),
        *rootglob("var/guix/profiles/system/kernel/vmlinuz"),
        *rootglob("var/guix/profiles/system/kernel/Image"),
        *rootglob("run/current-system/kernel"),
        *rootglob("run/current-system/kernel/vmlinuz"),
        *rootglob("run/current-system/kernel/Image"),
        *rootglob("run/booted-system/kernel"),
        *rootglob("run/booted-system/kernel/vmlinuz"),
        *rootglob("run/booted-system/kernel/Image"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue
        kernels[None] = fr
        break

    for f in (
        *rootglob("lib/modules/*/initrd"),
        *rootglob("lib/modules/*/initramfs"),
        *rootglob("lib/modules/*/initrd.img"),
        *rootglob("lib/modules/*/initramfs.img"),
        *rootglob("usr/lib/modules/*/initrd"),
        *rootglob("usr/lib/modules/*/initramfs"),
        *rootglob("usr/lib/modules/*/initrd.img"),
        *rootglob("usr/lib/modules/*/initramfs.img"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue
        release = f.parent.name
        initrds[release] = fr

    for f in (
        *bootglob("initrd-*.img"),
        *bootglob("initramfs-*.img"),
    ):
        fr = relresolve(f, root)
        if not f.is_file():
            continue
        _, _, release = f.name.partition("-")
        release = release[:-4]
        initrds[release] = fr

    for f in (
        *bootglob("initrd-*"),
        *bootglob("initrd.img-*"),
        *bootglob("initramfs-*"),
        *bootglob("initramfs.img-*"),
    ):
        fr = relresolve(f, root)
        if not fr.is_file():
            continue
        _, _, release = f.name.partition("-")
        if release == "extra":
            continue
        initrds[release] = fr

    for f in (
        *bootglob("initrd.img"),
        *bootglob("initrd"),
        *bootglob("initramfs-linux.img"),
        *bootglob("initramfs-vanilla"),
        *bootglob("initramfs"),
        *rootglob("initrd.img"),
        *rootglob("initrd"),
        *rootglob("initramfs"),
        *rootglob("nix/var/nix/profiles/system/initrd"),
        *rootglob("var/guix/profiles/system/initrd"),
        *rootglob("run/current-system/initrd"),
        *rootglob("run/booted-system/initrd"),
    ):
        fr = relresolve(f, root)
        if not f.is_file():
            continue
        initrds[None] = fr
        break

    for d in (
        *root.glob("usr/lib/linux-image-*"),
    ):
        dr = relresolve(d, root)
        if not dr.is_dir():
            continue
        _, _, release = d.name.partition("linux-image-")
        fdtdirs[release] = dr

    for d in (
        *rootglob("lib/firmware/*/device-tree"),
        *rootglob("lib/modules/*/dtb"),
        *rootglob("lib/modules/*/dtbs"),
        *rootglob("usr/lib/firmware/*/device-tree"),
        *rootglob("usr/lib/modules/*/dtb"),
        *rootglob("usr/lib/modules/*/dtbs"),
    ):
        dr = relresolve(d, root)
        if not dr.is_dir():
            continue
        release = d.parent.name
        fdtdirs[release] = dr

    for d in (
        *boot.glob("dtb-*"),
        *boot.glob("dtbs-*"),
    ):
        dr = relresolve(d, root)
        if not dr.is_dir():
            continue
        _, _, release = d.name.partition("-")
        fdtdirs[release] = dr

    for d in (
        *boot.glob("dtb/*"),
        *boot.glob("dtbs/*"),
    ):
        dr = relresolve(d, root)
        if not dr.is_dir():
            continue
        if d.name in kernels:
            fdtdirs[d.name] = dr

    for d in (
        *bootglob("dtbs"),
        *bootglob("dtb"),
        *rootglob("usr/share/dtbs"),
        *rootglob("usr/share/dtb"),
        *rootglob("nix/var/nix/profiles/system/dtbs"),
        *rootglob("var/guix/profiles/system/kernel/lib/dtbs"),
        *rootglob("run/current-system/dtbs"),
        *rootglob("run/current-system/kernel/lib/dtbs"),
        *rootglob("run/booted-system/dtbs"),
        *rootglob("run/booted-system/kernel/lib/dtbs"),
    ):
        dr = relresolve(d, root)
        if not dr.is_dir():
            continue
        # Duplicate dtb files means that the directory is split by
        # kernel release and we can't use it for a single release.
        dtbs = dr.glob("**/*.dtb")
        counts = collections.Counter(dtb.name for dtb in dtbs)
        if all(c <= 1 for c in counts.values()):
            fdtdirs[None] = dr
            break

    def nixos_generation_number(path):
        try:
            # "system-NNN-link"
            return int(path.name[7:-5])
        except:
            return -1

    for d in sorted(
        rootglob("nix/var/nix/profiles/system-*-link"),
        key=nixos_generation_number,
    ):
        dr = relresolve(d, root)
        name = d.name[:-5]
        if not dr.is_dir():
            continue

        fk = relresolve(dr / "kernel", root)
        if not fk.is_file():
            continue

        # Parent of the kernel symlink target has the Linux version
        # "/nix/store/${hash}-linux-${version}/Image"
        h, _, v = fk.parent.name.partition("-linux-")
        if not v:
            continue

        kernels[v] = fk
        kernels[f"{v}~{name}"] = fk

        # "/nix/store/${hash}-initrd-linux-${version}/initrd"
        fi = relresolve(dr / "initrd", root)
        if fi.is_file():
            initrds[v] = fi
            initrds[f"{v}~{name}"] = fi

        # "/nix/store/${hash}-linux-${version}/dtbs"
        dd = relresolve(dr / "dtbs", root)
        if dd.is_dir():
            fdtdirs[v] = dd
            fdtdirs[f"{v}~{name}"] = dd

        # Specialisations can have the same files as system profiles?
        for s in dr.glob("specialisation/*"):
            s = relresolve(s, root)
            if not s.is_dir():
                continue

            sk = relresolve(s / "kernel", root)
            si = relresolve(s / "initrd", root)
            sd = relresolve(s / "dtbs", root)

            sv = f"{v}~{name}~{s.name}"
            kernels[sv] = sk if sk.is_file() else fk
            initrds[sv] = si if si.is_file() else fi
            fdtdirs[sv] = sd if sd.is_dir() else dd

    for d in sorted(
        rootglob("var/guix/profiles/system-*-link"),
        key=nixos_generation_number,
    ):
        dr = relresolve(d, root)
        name = d.name[:-5]
        if not dr.is_dir():
            continue

        # "/gnu/store/${hash}-profile/"
        dk = relresolve(dr / "kernel", root)
        if not dk.is_dir():
            continue

        fk = relresolve(dk / "vmlinuz", root)
        if not fk.is_file():
            fk = relresolve(dk / "Image", root)
        if not fk.is_file():
            continue

        # kernel/vmlinuz symlink target has the Linux-libre version
        # "/gnu/store/${hash}-linux-module-database/vmlinuz", linking to
        # "/gnu/store/${hash}-linux-libre-${version}/vmlinuz"
        h, _, v = fk.parent.name.partition("-linux-libre-")
        if v:
            v = f"{v}-libre"
        else:
            h, _, v = fk.parent.name.partition("-linux-")
        if not v:
            continue

        kernels[v] = fk
        kernels[f"{v}~{name}"] = fk

        # "/gnu/store/${hash}-raw-initrd/initrd.cpio.gz"
        fi = relresolve(dr / "initrd", root)
        if fi.is_file():
            initrds[v] = fi
            initrds[f"{v}~{name}"] = fi

        # "/gnu/store/${hash}-linux-module-database/lib/dtbs", linking to
        # "/gnu/store/${hash}-linux-libre-${version}/lib/dtbs"
        dd = relresolve(dk / "lib/dtbs", root)
        if dd.is_dir():
            fdtdirs[v] = dd
            fdtdirs[f"{v}~{name}"] = dd

    if None in kernels:
        kernel, release = kernels[None], None
        for r, k in kernels.items():
            if k == kernel and r is not None:
                release = r
                break

        if release is not None:
            del kernels[None]
            if None in initrds:
                initrds.setdefault(release, initrds[None])
                del initrds[None]
            if None in fdtdirs:
                fdtdirs.setdefault(release, fdtdirs[None])
                del fdtdirs[None]

    releases = set((
        *kernels.keys(),
        *initrds.keys(),
        *fdtdirs.keys(),
    ))

    os_name = os_release(root=root).get("NAME", None)

    return sorted(
        KernelEntry(
            release,
            kernel=kernels.get(release, kernels.get(None, None)),
            initrd=initrds.get(release, initrds.get(None, None)),
            fdtdir=fdtdirs.get(release, fdtdirs.get(None, None)),
            os_name=os_name,
        ) for release in releases
    )


class KernelEntry:
    def __init__(self, release, kernel, initrd=None, fdtdir=None, os_name=None):
        self.release = release
        self.kernel = kernel
        self.initrd = initrd
        self.fdtdir = fdtdir
        self.os_name = os_name

    @property
    def description(self):
        if self.os_name is None:
            return "Linux {}".format(self.release)
        else:
            return "{}, with Linux {}".format(self.os_name, self.release)

    @property
    def arch(self):
        if self.kernel is None:
            return None

        kernel = Path(self.kernel)
        ftype = guess_filetype(kernel)

        if ftype in (
            "gzip", "xz", "zstd", "lzma", "lz4", "bzip2", "lzop",
            "unknown",
        ):
            with tempfile.TemporaryDirectory() as tmpdir:
                decomp = Path(tmpdir) / f"{kernel.name}-decomp"
                decomp = decompress(kernel, decomp)
                if decomp:
                    ftype = guess_filetype(decomp)

        if ftype.endswith("x86"):
            return Architecture("x86")
        elif ftype.endswith("amd64"):
            return Architecture("amd64")
        elif ftype.endswith("arm64"):
            return Architecture("arm64")
        elif ftype.endswith("arm"):
            return Architecture("arm")

    def _comparable_parts(self):
        pattern = "([^a-zA-Z0-9]?)([a-zA-Z]*)([0-9]*)"

        if self.release is None:
            return ()

        parts = []
        for sep, text, num in re.findall(pattern, self.release):
            # x.y.z > x.y-* == x.y* > x.y~*
            sep = {
                "~": -1,
                ".": 1,
            }.get(sep, 0)

            # x.y-* == x.y* > x.y > x.y-rc* == x.y-trunk*
            text = ({
                "rc": -1,
                "trunk": -1,
            }.get(text, 0), text)

            # Compare numbers as numbers
            num = int(num) if num else 0

            parts.append((sep, text, num))

        return tuple(parts)

    def __lt__(self, other):
        if not isinstance(other, KernelEntry):
            return NotImplemented

        return self._comparable_parts() < other._comparable_parts()

    def __gt__(self, other):
        if not isinstance(other, KernelEntry):
            return NotImplemented

        return self._comparable_parts() > other._comparable_parts()

    def __str__(self):
        return self.description

    def __repr__(self):
        return (
            "KernelEntry(release={!r}, kernel={!r}, initrd={!r}, fdtdir={!r}, os_name={!r})"
            .format(self.release, self.kernel, self.initrd, self.fdtdir, self.os_name)
        )


class Architecture(str):
    arm_32 = ["arm", "ARM", "armv7", "ARMv7", ]
    arm_64 = ["arm64", "ARM64", "aarch64", "AArch64"]
    arm = arm_32 + arm_64
    x86_32 = ["i386", "x86"]
    x86_64 = ["x86_64", "amd64", "AMD64"]
    x86 = x86_32 + x86_64
    all = arm + x86
    groups = (arm_32, arm_64, x86_32, x86_64)

    def __eq__(self, other):
        if isinstance(other, Architecture):
            for group in self.groups:
                if self in group and other in group:
                    return True
        return str(self) == str(other)

    def __ne__(self, other):
        if isinstance(other, Architecture):
            for group in self.groups:
                if self in group and other not in group:
                    return True
        return str(self) != str(other)

    @property
    def mkimage(self):
        if self in self.arm_32:
            return "arm"
        if self in self.arm_64:
            return "arm64"
        if self in self.x86_32:
            return "x86"
        if self in self.x86_64:
            return "x86_64"

    @property
    def vboot(self):
        if self in self.arm_32:
            return "arm"
        if self in self.arm_64:
            return "aarch64"
        if self in self.x86_32:
            return "x86"
        if self in self.x86_64:
            return "amd64"

    @property
    def kernel_arches(self):
        if self in self.arm_32:
            return self.arm_32
        if self in self.arm_64:
            return self.arm
        if self in self.x86_32:
            return self.x86_32
        if self in self.x86_64:
            return self.x86
