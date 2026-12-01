#!/usr/bin/env python3
"""
manage-euicc.py

A manager script to include or revert Google's eSIM Manager (EuiccGoogle) in the
device tree's PRODUCT_PACKAGES list, show current status, and scan the current
custom ROM source tree (treating the script's directory as ROM root) to check
whether Google eSIM (EuiccGoogle / EuiccSupportPixel / com.google.android.euicc)
is already shipped by the ROM or not.

Why this exists:
  Keeping EuiccGoogle out of the device tree git repo avoids conflicts because
  different custom ROMs handle Google eSIM differently (some ship EuiccGoogle or
  EuiccSupportPixel in vendor/gms or vendor/google, while others only ship
  permissions/EuiccPolicy stubs or nothing at all).

Usage:
  python3 manage-euicc.py             (interactive menu)
  python3 manage-euicc.py --apply     (add EuiccGoogle to device tree PRODUCT_PACKAGES)
  python3 manage-euicc.py --revert    (remove EuiccGoogle from device tree PRODUCT_PACKAGES)
  python3 manage-euicc.py --toggle    (toggle EuiccGoogle in device tree PRODUCT_PACKAGES)
  python3 manage-euicc.py --status    (show device tree status + ROM inclusion summary)
  python3 manage-euicc.py --search    (scan current ROM source for Google Euicc support)
"""

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


def _init_colors(enabled: bool = True) -> dict:
    if not enabled:
        return {k: "" for k in ("CYAN", "GREEN", "YELLOW", "RED", "BLUE", "DIM", "BOLD", "RESET")}
    return {
        "CYAN": "\033[96m",
        "GREEN": "\033[92m",
        "YELLOW": "\033[93m",
        "RED": "\033[91m",
        "BLUE": "\033[94m",
        "DIM": "\033[2m",
        "BOLD": "\033[1m",
        "RESET": "\033[0m",
    }


C = _init_colors(sys.stdout.isatty() and not os.environ.get("NO_COLOR"))

PACKAGE_NAME = "EuiccGoogle"
PATCH_COMMENT = "# eSIM (managed by manage-euicc.py)"
PATCH_BLOCK = f"{PATCH_COMMENT}\nPRODUCT_PACKAGES += \\\n    {PACKAGE_NAME}\n"

# Google eSIM module/package identifiers across different ROMs
GOOGLE_EUICC_MODULES = ("EuiccGoogle", "EuiccSupportPixel", "GoogleEuicc")
GOOGLE_EUICC_PKG_ID = "com.google.android.euicc"
ALT_EUICC_MODULES = ("OpenEuicc", "EasyEUICC", "OplusEuicc", "EuiccPolicy")

# Top-level dirs in an Android ROM root that never hold ROM/GMS app/package configs
SKIP_TOP_DIRS = {
    ".git",
    ".repo",
    "out",
    "art",
    "bionic",
    "bootable",
    "cts",
    "dalvik",
    "developers",
    "development",
    "docs",
    "external",
    "frameworks",
    "hardware",
    "kernel",
    "libcore",
    "libnativehelper",
    "ndk",
    "pdk",
    "platform_testing",
    "prebuilts",
    "sdk",
    "system",
    "test",
    "toolchain",
    "tools",
}

# Prebuilts subdirs containing multi-GB compilers/SDKs we shouldn't walk deeply
PREBUILTS_SCAN_SUBDIRS = ("apps", "priv-app", "product", "system", "common", "misc/common")

# Directories under packages/ to skip (huge test suites / AdServices CSVs)
SKIP_PACKAGES_SUBPATHS = (
    os.path.join("packages", "modules", "AdServices"),
    os.path.join("packages", "modules", "Connectivity", "tests"),
    os.path.join("packages", "apps", "Settings", "tests"),
)


@dataclass
class MatchHit:
    rel_path: str
    line_no: int
    line: str
    kind: str  # apk, module, mk_active, mk_comment, mk_disabled, permission, sysconfig, policy, flag, alt_lpa


@dataclass
class RomScanResult:
    rom_root: str
    # Tier 1: ROM genuinely builds/ships Google eSIM APK or module outside target DT
    rom_google_apks: List[MatchHit] = field(default_factory=list)
    rom_google_modules: List[MatchHit] = field(default_factory=list)
    rom_google_mk_active: List[MatchHit] = field(default_factory=list)
    # Tier 2: Dormant / commented / disabled references in ROM vendor trees
    rom_google_dormant: List[MatchHit] = field(default_factory=list)
    # Tier 3: Supporting permissions / sysconfig / EuiccPolicy / flags (NOT an APK)
    rom_permissions_sysconfig: List[MatchHit] = field(default_factory=list)
    rom_euicc_policy: List[MatchHit] = field(default_factory=list)
    rom_alt_lpa: List[MatchHit] = field(default_factory=list)
    rom_euicc_flags: List[MatchHit] = field(default_factory=list)
    # Device/vendor tree local assets
    dt_assets: List[MatchHit] = field(default_factory=list)

    @property
    def rom_ships_google_euicc(self) -> bool:
        """True if the ROM (outside the target device tree) appears to ship Google eSIM."""
        if self.rom_google_mk_active or self.rom_google_modules:
            return True
        # An APK paired with active build integration counts; even standalone APK in vendor/gms is a strong signal
        if self.rom_google_apks:
            return True
        return False


def looks_like_rom_root(path: str) -> bool:
    return os.path.isdir(path) and (
        os.path.isdir(os.path.join(path, "device"))
        or os.path.isdir(os.path.join(path, "vendor"))
        or os.path.isdir(os.path.join(path, "build", "soong"))
    )


def resolve_rom_root(override: Optional[str] = None) -> str:
    if override:
        return os.path.abspath(override)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if looks_like_rom_root(script_dir):
        return script_dir
    cwd = os.getcwd()
    if looks_like_rom_root(cwd):
        return cwd
    return script_dir


def find_device_tree(rom_root: str, override: Optional[str] = None) -> Optional[str]:
    """Locate the target device tree (prefers one defining EuiccGoogle or device/xiaomi/pudding)."""
    if override:
        cand = override if os.path.isabs(override) else os.path.join(rom_root, override)
        return os.path.abspath(cand)

    device_dir = os.path.join(rom_root, "device")
    if not os.path.isdir(device_dir):
        return None

    # 1. Look for device/*/* defining EuiccGoogle in Android.bp or Android.mk
    candidates: List[str] = []
    try:
        for oem in sorted(os.listdir(device_dir)):
            if oem in ("google", "generic", "sample", "common"):
                continue
            oem_path = os.path.join(device_dir, oem)
            if not os.path.isdir(oem_path):
                continue
            for dev in sorted(os.listdir(oem_path)):
                dev_path = os.path.join(oem_path, dev)
                if not os.path.isdir(dev_path):
                    continue
                for fn in ("Android.bp", "Android.mk"):
                    fpath = os.path.join(dev_path, fn)
                    if os.path.isfile(fpath):
                        try:
                            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                                txt = f.read()
                            if re.search(r'\bEuiccGoogle\b', txt):
                                candidates.append(dev_path)
                                break
                        except OSError:
                            pass
    except OSError:
        pass

    pudding_dir = os.path.join(device_dir, "xiaomi", "pudding")
    if pudding_dir in candidates:
        return pudding_dir
    if candidates:
        return candidates[0]
    if os.path.isdir(pudding_dir):
        return pudding_dir
    return None


def get_target_makefile(device_tree: str) -> str:
    """Choose the primary product makefile in the device tree to patch."""
    for name in ("device.mk", "common.mk"):
        p = os.path.join(device_tree, name)
        if os.path.isfile(p):
            return p
    # Fallback: pick first *.mk defining PRODUCT_PACKAGES
    for fn in sorted(os.listdir(device_tree)):
        if fn.endswith(".mk"):
            p = os.path.join(device_tree, fn)
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    if "PRODUCT_PACKAGES" in f.read():
                        return p
            except OSError:
                pass
    return os.path.join(device_tree, "device.mk")


def find_dt_mk_files(device_tree: str) -> List[str]:
    """List top-level .mk files in the device tree."""
    if not device_tree or not os.path.isdir(device_tree):
        return []
    mks = []
    for fn in sorted(os.listdir(device_tree)):
        if fn.endswith(".mk") and os.path.isfile(os.path.join(device_tree, fn)):
            mks.append(os.path.join(device_tree, fn))
    return mks


def is_package_in_mk(mk_path: str, package_name: str = PACKAGE_NAME) -> List[Tuple[int, str]]:
    """Return list of (line_no, line) where package_name is actively included in PRODUCT_PACKAGES."""
    if not os.path.isfile(mk_path):
        return []
    hits: List[Tuple[int, str]] = []
    in_product_packages = False
    pkg_re = re.compile(rf"(^|[\s+=]){re.escape(package_name)}(\s|\\|$)")

    with open(mk_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    for idx, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            if in_product_packages and not stripped.endswith("\\"):
                # Blank or standalone comment ends multiline assignment unless escaped
                if not stripped:
                    in_product_packages = False
            continue

        code = raw.split("#", 1)[0].rstrip()
        if re.match(r"^\s*PRODUCT_PACKAGES\b.*[:+?]?=", code):
            in_product_packages = True
            if pkg_re.search(code.split("=", 1)[1]):
                hits.append((idx, raw.rstrip("\r\n")))
            in_product_packages = code.rstrip().endswith("\\")
        elif in_product_packages:
            if pkg_re.search(code):
                hits.append((idx, raw.rstrip("\r\n")))
            in_product_packages = code.rstrip().endswith("\\")

    return hits


def check_dt_module_and_vendor(rom_root: str, device_tree: Optional[str]) -> dict:
    """Check whether EuiccGoogle Soong module and vendor APK filegroup exist."""
    info = {
        "dt_module_file": None,
        "vendor_dirs": [],
        "vendor_apk": None,
    }
    if not device_tree or not os.path.isdir(device_tree):
        return info

    bp_path = os.path.join(device_tree, "Android.bp")
    if os.path.isfile(bp_path):
        try:
            with open(bp_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            if re.search(r'name:\s*"EuiccGoogle"', content):
                info["dt_module_file"] = os.path.relpath(bp_path, rom_root)
            m = re.search(r'imports:\s*\[([^\]]+)\]', content)
            if m:
                for imp in re.findall(r'"([^"]+)"', m.group(1)):
                    info["vendor_dirs"].append(imp)
        except OSError:
            pass

    # Infer vendor/<oem>/<device> even if no imports found
    rel_dt = os.path.relpath(device_tree, rom_root)
    if rel_dt.startswith(f"device{os.sep}"):
        parts = rel_dt.split(os.sep)
        if len(parts) >= 3:
            inferred = os.path.join("vendor", parts[1], parts[2])
            if inferred not in info["vendor_dirs"]:
                info["vendor_dirs"].append(inferred)

    for vdir in info["vendor_dirs"]:
        abs_vdir = os.path.join(rom_root, vdir)
        if not os.path.isdir(abs_vdir):
            continue
        for root, dirs, files in os.walk(abs_vdir):
            dirs[:] = [d for d in dirs if d != ".git"]
            for fn in files:
                if fn.lower() == "euiccgoogle.apk":
                    info["vendor_apk"] = os.path.relpath(os.path.join(root, fn), rom_root)
                    return info
    return info


def get_dt_status(rom_root: str, device_tree: Optional[str]) -> Tuple[bool, List[Tuple[str, int, str]]]:
    """Return (is_included, [(rel_mk_path, line_no, line), ...])."""
    if not device_tree:
        return False, []
    found: List[Tuple[str, int, str]] = []
    for mk in find_dt_mk_files(device_tree):
        rel = os.path.relpath(mk, rom_root)
        for ln, txt in is_package_in_mk(mk, PACKAGE_NAME):
            found.append((rel, ln, txt))
    return len(found) > 0, found


def get_git_dirty_status(repo_dir: str) -> Optional[str]:
    if not repo_dir or not os.path.exists(os.path.join(repo_dir, ".git")):
        return None
    try:
        res = subprocess.run(
            ["git", "-C", repo_dir, "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def scan_rom_for_euicc(rom_root: str, device_tree: Optional[str] = None) -> RomScanResult:
    """
    Scan the current ROM source tree (excluding build artifacts, toolchains, and .repo/.git)
    to determine if the ROM already ships Google eSIM (EuiccGoogle / EuiccSupportPixel).
    """
    result = RomScanResult(rom_root=rom_root)
    dt_info = check_dt_module_and_vendor(rom_root, device_tree)

    dt_rel = os.path.relpath(device_tree, rom_root) if device_tree else None
    local_vendor_rels = set(dt_info["vendor_dirs"])

    def is_local_dt_or_vendor(rel_path: str) -> bool:
        norm = rel_path.replace(os.sep, "/")
        if dt_rel:
            dt_norm = dt_rel.replace(os.sep, "/")
            if norm == dt_norm or norm.startswith(dt_norm + "/"):
                return True
        for vrel in local_vendor_rels:
            v_norm = vrel.replace(os.sep, "/")
            if norm == v_norm or norm.startswith(v_norm + "/"):
                return True
        return False

    # Directories at ROM root to scan
    scan_roots: List[str] = []
    try:
        for entry in os.scandir(rom_root):
            if not entry.is_dir():
                continue
            name = entry.name
            if name in SKIP_TOP_DIRS:
                continue
            scan_roots.append(entry.path)
    except OSError:
        return result

    # Also selectively scan prebuilt/external dirs that might contain prebuilt LPAs
    for sub in PREBUILTS_SCAN_SUBDIRS:
        p = os.path.join(rom_root, "prebuilts", sub)
        if os.path.isdir(p):
            scan_roots.append(p)

    ext_dir = os.path.join(rom_root, "external")
    if os.path.isdir(ext_dir):
        try:
            for entry in os.scandir(ext_dir):
                if entry.is_dir() and any(k in entry.name.lower() for k in ("euicc", "esim", "lpa")):
                    scan_roots.append(entry.path)
        except OSError:
            pass

    # Include build/make/target/product if build/ exists (already included unless skipped; build/ is not in SKIP_TOP_DIRS)
    google_mod_re = re.compile(r"\b(EuiccGoogle|EuiccSupportPixel|GoogleEuicc)\b")
    alt_lpa_re = re.compile(r"\b(OpenEuicc|EasyEUICC)\b")
    euicc_flag_re = re.compile(r"\b[A-Z0-9_]*EUICC[A-Z0-9_]*\b")
    bp_name_re = re.compile(r'\bname\s*:\s*"(EuiccGoogle|EuiccSupportPixel|GoogleEuicc|EuiccPolicy|OpenEuicc|EasyEUICC)"')
    mk_mod_re = re.compile(r"\bLOCAL_MODULE\s*:?=\s*(EuiccGoogle|EuiccSupportPixel|GoogleEuicc|EuiccPolicy|OpenEuicc|EasyEUICC)\b")
    prod_pkg_re = re.compile(r"^\s*PRODUCT_PACKAGES\b.*[:+?]?=")

    skip_pkg_abs = tuple(os.path.join(rom_root, sp) for sp in SKIP_PACKAGES_SUBPATHS)

    def walk_and_scan(base_dir: str):
        stack = [base_dir]
        while stack:
            cur = stack.pop()
            if cur.startswith(skip_pkg_abs):
                continue
            try:
                with os.scandir(cur) as it:
                    entries = list(it)
            except OSError:
                continue

            for entry in entries:
                name = entry.name
                if name in (".git", ".repo", "__pycache__", "tests", "test", "unit_tests"):
                    continue

                if entry.is_dir(follow_symlinks=False):
                    # Under build/, only inspect build/make/target/product or build/soong? Skip huge build/bazel/soong tests
                    rel = os.path.relpath(entry.path, rom_root)
                    if rel.startswith(f"build{os.sep}") and not (
                        rel.startswith(f"build{os.sep}make{os.sep}target")
                        or rel == f"build{os.sep}make"
                    ):
                        continue
                    # Under device/, skip google/generic/sample unless looking for vendor overlays, and only keep target DT or product mks
                    if rel.startswith(f"device{os.sep}google{os.sep}"):
                        continue
                    # Under packages/, skip huge unrelated subtrees like modules/* unless euicc-related, and cts/test APKs
                    if rel.startswith(f"packages{os.sep}modules{os.sep}") and "euicc" not in name.lower():
                        continue
                    stack.append(entry.path)
                    continue

                if not entry.is_file(follow_symlinks=False):
                    continue

                rel_path = os.path.relpath(entry.path, rom_root)
                lower = name.lower()
                local_asset = is_local_dt_or_vendor(rel_path)

                # 1. Check APK / disabled build files by filename
                if lower.endswith(".apk") and "euicc" in lower:
                    hit = MatchHit(rel_path, 0, name, "apk")
                    if local_asset:
                        result.dt_assets.append(hit)
                    elif "google" in lower or "pixel" in lower:
                        result.rom_google_apks.append(hit)
                    else:
                        result.rom_alt_lpa.append(hit)
                    continue

                if lower in ("android.mk.disabled", "android.bp.disabled") and "euicc" in rel_path.lower():
                    hit = MatchHit(rel_path, 0, name, "mk_disabled")
                    if local_asset:
                        result.dt_assets.append(hit)
                    else:
                        result.rom_google_dormant.append(hit)
                    continue

                # 2. Only read relevant text build/config files
                is_bp = lower.endswith(".bp")
                is_mk = lower.endswith(".mk")
                is_relevant_xml = lower.endswith(".xml") and (
                    "euicc" in lower or "permission" in rel_path.lower() or "sysconfig" in rel_path.lower()
                )
                if not (is_bp or is_mk or is_relevant_xml):
                    continue

                # Skip giant unrelated files (> 2 MB except vendor Android.bp which can be large)
                try:
                    size = entry.stat(follow_symlinks=False).st_size
                    if size > 4 * 1024 * 1024:
                        continue
                except OSError:
                    continue

                try:
                    with open(entry.path, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                except OSError:
                    continue

                # Quick substring filter before line parsing
                content_lower = content.lower()
                if "euicc" not in content_lower:
                    continue

                lines = content.splitlines()

                if is_bp or name == "Android.mk":
                    for i, line in enumerate(lines, start=1):
                        s = line.strip()
                        if s.startswith("//") or s.startswith("#"):
                            continue
                        m = bp_name_re.search(line) or mk_mod_re.search(line)
                        if m:
                            mod = m.group(1)
                            hit = MatchHit(rel_path, i, s, "module")
                            if local_asset:
                                result.dt_assets.append(hit)
                            elif mod in GOOGLE_EUICC_MODULES:
                                result.rom_google_modules.append(hit)
                            elif mod == "EuiccPolicy":
                                result.rom_euicc_policy.append(hit)
                            else:
                                result.rom_alt_lpa.append(hit)
                        elif GOOGLE_EUICC_PKG_ID in line:
                            hit = MatchHit(rel_path, i, s, "module")
                            if "EuiccPolicy" in rel_path:
                                result.rom_euicc_policy.append(hit)
                            elif local_asset:
                                result.dt_assets.append(hit)
                            else:
                                result.rom_google_modules.append(hit)
                    continue

                if lower.endswith(".mk"):
                    in_prod_pkgs = False
                    for i, line in enumerate(lines, start=1):
                        s = line.strip()
                        is_comment = s.startswith("#")
                        code = line.split("#", 1)[0].rstrip() if not is_comment else ""

                        if not is_comment:
                            if prod_pkg_re.match(code):
                                in_prod_pkgs = True
                            elif in_prod_pkgs and not s:
                                in_prod_pkgs = False

                        if google_mod_re.search(line) or GOOGLE_EUICC_PKG_ID in line:
                            if is_comment:
                                hit = MatchHit(rel_path, i, s, "mk_comment")
                                if local_asset:
                                    result.dt_assets.append(hit)
                                else:
                                    result.rom_google_dormant.append(hit)
                            elif in_prod_pkgs:
                                hit = MatchHit(rel_path, i, s, "mk_active")
                                if local_asset:
                                    result.dt_assets.append(hit)
                                else:
                                    result.rom_google_mk_active.append(hit)
                            elif "PRODUCT_COPY_FILES" in line or ".apk" in line.lower():
                                hit = MatchHit(rel_path, i, s, "mk_active")
                                if local_asset:
                                    result.dt_assets.append(hit)
                                else:
                                    result.rom_google_mk_active.append(hit)
                            else:
                                # XML permission copy or other mk reference
                                hit = MatchHit(rel_path, i, s, "permission")
                                if local_asset:
                                    result.dt_assets.append(hit)
                                else:
                                    result.rom_permissions_sysconfig.append(hit)
                        elif not is_comment and alt_lpa_re.search(code):
                            result.rom_alt_lpa.append(MatchHit(rel_path, i, s, "alt_lpa"))
                        elif not is_comment and "EuiccPolicy" in code:
                            result.rom_euicc_policy.append(MatchHit(rel_path, i, s, "policy"))
                        elif not is_comment and euicc_flag_re.search(code):
                            # Record ROM-level flags (outside device/)
                            if not rel_path.startswith(f"device{os.sep}"):
                                result.rom_euicc_flags.append(MatchHit(rel_path, i, s, "flag"))

                        if not is_comment and in_prod_pkgs:
                            in_prod_pkgs = code.rstrip().endswith("\\")
                    continue

                if lower.endswith(".xml"):
                    for i, line in enumerate(lines, start=1):
                        if GOOGLE_EUICC_PKG_ID in line:
                            s = line.strip()
                            hit = MatchHit(rel_path, i, s, "permission")
                            if local_asset:
                                result.dt_assets.append(hit)
                            elif "EuiccPolicy" in rel_path:
                                result.rom_euicc_policy.append(hit)
                            else:
                                result.rom_permissions_sysconfig.append(hit)
                            break  # One representative line per XML file is plenty

    for root_dir in scan_roots:
        walk_and_scan(root_dir)

    return result


def add_euicc_to_mk(mk_path: str) -> Tuple[bool, str]:
    """Add EuiccGoogle to PRODUCT_PACKAGES in mk_path cleanly."""
    if not os.path.isfile(mk_path):
        return False, f"File not found: {mk_path}"

    with open(mk_path, "r", encoding="utf-8") as f:
        content = f.read()

    if is_package_in_mk(mk_path, PACKAGE_NAME):
        return True, "already_present"

    # Prefer inserting cleanly right before '# Overlays' section (matching device.mk style)
    anchor_re = re.compile(r"^([ \t]*# Overlays\r?\n)", flags=re.MULTILINE)
    if anchor_re.search(content):
        new_content = anchor_re.sub(
            f"{PATCH_BLOCK}\n\\1",
            content,
            count=1,
        )
    else:
        sep = "" if (not content or content.endswith("\n\n")) else ("\n" if content.endswith("\n") else "\n\n")
        new_content = f"{content}{sep}{PATCH_BLOCK}"

    with open(mk_path, "w", encoding="utf-8") as f:
        f.write(new_content)
    return True, "added"


def remove_euicc_from_mk(mk_path: str) -> Tuple[bool, str]:
    """Remove EuiccGoogle cleanly from mk_path (both managed block and any manual entries)."""
    if not os.path.isfile(mk_path):
        return False, f"File not found: {mk_path}"

    with open(mk_path, "r", encoding="utf-8") as f:
        original = f.read()

    if not is_package_in_mk(mk_path, PACKAGE_NAME):
        return True, "already_absent"

    content = original

    # 1. Remove exact managed block first (preserving clean git diff!)
    managed_re = re.compile(
        rf"(?:\r?\n)?^[ \t]*{re.escape(PATCH_COMMENT)}\r?\n"
        rf"^[ \t]*PRODUCT_PACKAGES[ \t]*\+?=[ \t]*\\\r?\n"
        rf"^[ \t]*{re.escape(PACKAGE_NAME)}[ \t]*\r?\n(?:\r?\n)?",
        flags=re.MULTILINE,
    )
    if managed_re.search(content):
        # Replace with a single newline only if the match consumed newlines on both sides in middle of file
        def _clean_sub(m: re.Match) -> str:
            start, end = m.span()
            if start > 0 and end < len(content):
                return "\n"
            return ""
        content = managed_re.sub(_clean_sub, content, count=1)

    # 2. If still present (e.g. manually added anywhere else in PRODUCT_PACKAGES), remove cleanly
    if re.search(rf"\b{re.escape(PACKAGE_NAME)}\b", content):
        lines = content.splitlines(keepends=True)
        out: List[str] = []
        i = 0
        pkg_only_line = re.compile(rf"^[ \t]*{re.escape(PACKAGE_NAME)}[ \t]*(\\?)\r?\n?$")
        single_line_assign = re.compile(
            rf"^[ \t]*PRODUCT_PACKAGES[ \t]*\+?=[ \t]*{re.escape(PACKAGE_NAME)}[ \t]*\r?\n?$"
        )
        header_with_pkg_only = re.compile(
            rf"^[ \t]*PRODUCT_PACKAGES[ \t]*\+?=[ \t]*\\\r?\n?$"
        )

        while i < len(lines):
            line = lines[i]
            if single_line_assign.match(line):
                i += 1
                continue

            m_item = pkg_only_line.match(line)
            if m_item:
                has_backslash = bool(m_item.group(1))
                # If this was the ONLY item under `PRODUCT_PACKAGES += \`
                if not has_backslash and out and header_with_pkg_only.match(out[-1]):
                    out.pop()
                    # Also pop an immediately preceding '# eSIM' comment if it belonged only to this block
                    if out and re.match(r"^[ \t]*#\s*eSIM\b", out[-1]):
                        out.pop()
                    i += 1
                    continue
                # If this was the last item of a multi-line block (no backslash), strip backslash from previous line
                if not has_backslash and out:
                    prev = out[-1]
                    newline = "\r\n" if prev.endswith("\r\n") else ("\n" if prev.endswith("\n") else "")
                    prev_stripped = prev.rstrip("\r\n")
                    if prev_stripped.rstrip().endswith("\\"):
                        prev_stripped = re.sub(r"[ \t]*\\$", "", prev_stripped)
                        out[-1] = prev_stripped + newline
                i += 1
                continue

            out.append(line)
            i += 1

        content = "".join(out)

    if content != original:
        with open(mk_path, "w", encoding="utf-8") as f:
            f.write(content)
        return True, "removed"
    return True, "already_absent"


def print_search_report(rom_root: str, device_tree: Optional[str], scan: RomScanResult):
    print(f"\n{C['BOLD']}{C['CYAN']}=== ROM Source Google eSIM (Euicc) Search ==={C['RESET']}")
    print(f"ROM Root: {C['BOLD']}{rom_root}{C['RESET']}")
    dt_disp = os.path.relpath(device_tree, rom_root) if device_tree else "NOT FOUND"
    print(f"Device Tree: {C['BOLD']}{dt_disp}{C['RESET']}\n")

    # 1. ROM-level Google Euicc packages / modules
    print(f"{C['BOLD']}[1] ROM-Wide Google Euicc Packages / Modules (outside device tree):{C['RESET']}")
    has_active_rom_euicc = False

    if scan.rom_google_apks:
        has_active_rom_euicc = True
        print(f"  {C['RED']}• Google Euicc APKs found:{C['RESET']}")
        for h in scan.rom_google_apks:
            print(f"      - {h.rel_path}")

    if scan.rom_google_modules:
        has_active_rom_euicc = True
        print(f"  {C['RED']}• Google Euicc build modules (Android.bp/Android.mk):{C['RESET']}")
        for h in scan.rom_google_modules:
            print(f"      - {h.rel_path}:{h.line_no}: {h.line}")

    if scan.rom_google_mk_active:
        has_active_rom_euicc = True
        print(f"  {C['RED']}• Active PRODUCT_PACKAGES / makefile entries:{C['RESET']}")
        for h in scan.rom_google_mk_active:
            print(f"      - {h.rel_path}:{h.line_no}: {h.line}")

    if not has_active_rom_euicc:
        print(f"  {C['GREEN']}• None found — this ROM does NOT appear to ship EuiccGoogle / EuiccSupportPixel.{C['RESET']}")

    # 2. Dormant / Disabled / Commented
    if scan.rom_google_dormant:
        print(f"\n{C['BOLD']}[2] Dormant / Disabled / Commented Google Euicc References:{C['RESET']}")
        for h in scan.rom_google_dormant:
            print(f"  {C['YELLOW']}- {h.rel_path}" + (f":{h.line_no}: {h.line}" if h.line_no else "") + C["RESET"])

    # 3. Supporting permissions / sysconfig / EuiccPolicy / flags
    print(f"\n{C['BOLD']}[3] ROM Permissions, Sysconfig & Policy Helpers (NOT the LPA app itself):{C['RESET']}")
    if not (scan.rom_permissions_sysconfig or scan.rom_euicc_policy or scan.rom_euicc_flags or scan.rom_alt_lpa):
        print(f"  {C['DIM']}• None found.{C['RESET']}")
    else:
        for h in scan.rom_permissions_sysconfig:
            print(f"  {C['CYAN']}- [perm/sysconfig] {h.rel_path}:{h.line_no}: {h.line}{C['RESET']}")
        for h in scan.rom_euicc_policy:
            print(f"  {C['CYAN']}- [EuiccPolicy]    {h.rel_path}:{h.line_no}: {h.line}{C['RESET']}")
        for h in scan.rom_alt_lpa:
            print(f"  {C['BLUE']}- [other LPA]      {h.rel_path}" + (f":{h.line_no}: {h.line}" if h.line_no else "") + C["RESET"])
        for h in scan.rom_euicc_flags:
            print(f"  {C['YELLOW']}- [build flag]     {h.rel_path}:{h.line_no}: {h.line}{C['RESET']}")

    # 4. Local Device / Vendor Tree assets
    print(f"\n{C['BOLD']}[4] Local Device / Vendor Tree eSIM Assets:{C['RESET']}")
    if scan.dt_assets:
        for h in scan.dt_assets:
            loc = f"{h.rel_path}:{h.line_no}" if h.line_no else h.rel_path
            print(f"  - {loc}" + (f": {h.line}" if h.line_no else ""))
    else:
        print(f"  {C['YELLOW']}• No local EuiccGoogle assets detected in device/vendor tree.{C['RESET']}")

    # 5. Recommendation
    print(f"\n{C['BOLD']}Verdict:{C['RESET']}")
    if scan.rom_ships_google_euicc:
        print(
            f"  {C['RED']}{C['BOLD']}ROM INCLUDES GOOGLE EUICC{C['RESET']} — "
            f"{C['YELLOW']}DO NOT APPLY the device tree patch (risk of duplicate module / install conflict).{C['RESET']}\n"
        )
    else:
        print(
            f"  {C['GREEN']}{C['BOLD']}ROM DOES NOT INCLUDE GOOGLE EUICC{C['RESET']} — "
            f"{C['GREEN']}SAFE TO APPLY in device tree PRODUCT_PACKAGES (if building with GMS).{C['RESET']}\n"
        )


def print_status(rom_root: str, device_tree: Optional[str], scan: Optional[RomScanResult] = None):
    if scan is None:
        scan = scan_rom_for_euicc(rom_root, device_tree)

    dt_info = check_dt_module_and_vendor(rom_root, device_tree)
    included, hits = get_dt_status(rom_root, device_tree)
    target_mk = get_target_makefile(device_tree) if device_tree else None
    git_dirty = get_git_dirty_status(device_tree) if device_tree else None

    dt_state = (
        f"{C['GREEN']}{C['BOLD']}INCLUDED (Patched in DT){C['RESET']}"
        if included
        else f"{C['YELLOW']}{C['BOLD']}NOT INCLUDED (Clean / Reverted){C['RESET']}"
    )
    rom_state = (
        f"{C['RED']}{C['BOLD']}YES — ROM already ships Google Euicc{C['RESET']}"
        if scan.rom_ships_google_euicc
        else f"{C['GREEN']}{C['BOLD']}NO — Safe to include in DT (with GMS){C['RESET']}"
    )

    print(f"\n{C['BOLD']}=== EuiccGoogle Manager Status ==={C['RESET']}")
    print(f"ROM Root:               {rom_root}")
    print(f"Device Tree:            {os.path.relpath(device_tree, rom_root) if device_tree else 'NOT FOUND'}")
    print(f"Target Makefile:        {os.path.relpath(target_mk, rom_root) if target_mk else 'N/A'}")
    print(f"DT PRODUCT_PACKAGES:    {dt_state}")
    print(f"DT Soong Module:        {dt_info['dt_module_file'] or C['RED'] + 'MISSING in Android.bp' + C['RESET']}")
    print(f"Vendor EuiccGoogle APK: {dt_info['vendor_apk'] or C['YELLOW'] + 'NOT FOUND (check vendor blobs)' + C['RESET']}")
    print(f"ROM Ships Google Euicc: {rom_state}")

    if hits:
        print("\nActive DT PRODUCT_PACKAGES entries:")
        for rel, ln, txt in hits:
            print(f"  - {rel}:{ln}: {txt}")

    if git_dirty is not None:
        dirty_label = C["YELLOW"] + "MODIFIED" + C["RESET"] if git_dirty else C["GREEN"] + "CLEAN" + C["RESET"]
        print(f"\nDevice Tree Git State:  {dirty_label}")
        if git_dirty:
            for line in git_dirty.splitlines():
                print(f"  {line}")

    if included and scan.rom_ships_google_euicc:
        print(
            f"\n{C['RED']}{C['BOLD']}[!] CONFLICT WARNING:{C['RESET']} "
            f"Both the device tree AND this ROM include Google Euicc. Consider reverting the DT patch."
        )
    print()


def apply_patch(rom_root: str, device_tree: Optional[str], force: bool = False, interactive: bool = False) -> bool:
    if not device_tree or not os.path.isdir(device_tree):
        print(f"{C['RED']}Error: Could not locate device tree directory.{C['RESET']}")
        return False

    target_mk = get_target_makefile(device_tree)
    rel_mk = os.path.relpath(target_mk, rom_root)

    included, hits = get_dt_status(rom_root, device_tree)
    if included:
        print(f"\n{C['GREEN']}[*] EuiccGoogle is already included in {rel_mk} (line {hits[0][1]}).{C['RESET']}\n")
        return True

    dt_info = check_dt_module_and_vendor(rom_root, device_tree)
    if not dt_info["dt_module_file"]:
        print(f"{C['YELLOW']}[!] Warning: No EuiccGoogle module found in {os.path.relpath(device_tree, rom_root)}/Android.bp.{C['RESET']}")
    if not dt_info["vendor_apk"]:
        print(f"{C['YELLOW']}[!] Warning: EuiccGoogle.apk not found in vendor tree ({', '.join(dt_info['vendor_dirs']) or 'unknown'}).{C['RESET']}")

    scan = scan_rom_for_euicc(rom_root, device_tree)
    if scan.rom_ships_google_euicc and not force:
        print(f"\n{C['RED']}{C['BOLD']}[!] Conflict detected:{C['RESET']} This ROM source already includes Google Euicc:")
        for h in (scan.rom_google_apks + scan.rom_google_modules + scan.rom_google_mk_active)[:8]:
            loc = f"{h.rel_path}:{h.line_no}" if h.line_no else h.rel_path
            print(f"    - {loc}")
        if interactive:
            ans = input(f"{C['YELLOW']}Apply to {rel_mk} anyway? [y/N]: {C['RESET']}").strip().lower()
            if ans not in ("y", "yes"):
                print("Aborted.\n")
                return False
        else:
            print(f"{C['YELLOW']}Aborting to avoid duplicate build conflict. Re-run with --force to override.{C['RESET']}\n")
            return False

    print(f"\n{C['YELLOW']}==> Including {PACKAGE_NAME} in {rel_mk}...{C['RESET']}")
    ok, state = add_euicc_to_mk(target_mk)
    if not ok:
        print(f"  {C['RED']}Error: {state}{C['RESET']}\n")
        return False

    print(f"  {C['GREEN']}[+] Added {PACKAGE_NAME} to PRODUCT_PACKAGES in: {rel_mk}{C['RESET']}")
    print(f"  {C['DIM']}(Run with --revert before committing or pushing your device tree.){C['RESET']}\n")
    return True


def revert_patch(rom_root: str, device_tree: Optional[str]) -> bool:
    if not device_tree or not os.path.isdir(device_tree):
        print(f"{C['RED']}Error: Could not locate device tree directory.{C['RESET']}")
        return False

    included, _ = get_dt_status(rom_root, device_tree)
    if not included:
        print(f"\n{C['YELLOW']}[*] EuiccGoogle is not included in {os.path.relpath(device_tree, rom_root)} makefiles.{C['RESET']}\n")
        return True

    print(f"\n{C['YELLOW']}==> Reverting {PACKAGE_NAME} from {os.path.relpath(device_tree, rom_root)}...{C['RESET']}")
    for mk in find_dt_mk_files(device_tree):
        if is_package_in_mk(mk, PACKAGE_NAME):
            ok, state = remove_euicc_from_mk(mk)
            rel_mk = os.path.relpath(mk, rom_root)
            if ok and state == "removed":
                print(f"  {C['GREEN']}[+] Removed {PACKAGE_NAME} from: {rel_mk}{C['RESET']}")
            elif not ok:
                print(f"  {C['RED']}[!] Failed on {rel_mk}: {state}{C['RESET']}")
                return False

    git_dirty = get_git_dirty_status(device_tree)
    if git_dirty == "":
        print(f"  {C['GREEN']}[+] Device tree git working tree is clean.{C['RESET']}\n")
    elif git_dirty is not None:
        print(f"  {C['YELLOW']}[*] Remaining git changes in device tree:{C['RESET']}\n{git_dirty}\n")
    else:
        print()
    return True


def toggle_patch(rom_root: str, device_tree: Optional[str], force: bool = False, interactive: bool = False) -> bool:
    included, _ = get_dt_status(rom_root, device_tree)
    if included:
        return revert_patch(rom_root, device_tree)
    return apply_patch(rom_root, device_tree, force=force, interactive=interactive)


def print_banner(rom_root: str, device_tree: Optional[str]):
    included, _ = get_dt_status(rom_root, device_tree)
    scan = scan_rom_for_euicc(rom_root, device_tree)
    dt_label = (
        f"{C['GREEN']}{C['BOLD']}INCLUDED in DT{C['RESET']}"
        if included
        else f"{C['YELLOW']}{C['BOLD']}NOT INCLUDED in DT{C['RESET']}"
    )
    rom_label = (
        f"{C['RED']}{C['BOLD']}YES (Do Not Patch DT){C['RESET']}"
        if scan.rom_ships_google_euicc
        else f"{C['GREEN']}{C['BOLD']}NO (Safe to Patch DT){C['RESET']}"
    )
    dt_disp = os.path.relpath(device_tree, rom_root) if device_tree else "NOT FOUND"

    print(f"\n{C['BOLD']}{C['CYAN']}=========================================================={C['RESET']}")
    print(f"{C['BOLD']}{C['CYAN']}          Device Tree - EuiccGoogle Manager               {C['RESET']}")
    print(f"{C['BOLD']}{C['CYAN']}=========================================================={C['RESET']}")
    print(f" ROM Root:          {rom_root}")
    print(f" Device Tree:       {dt_disp}")
    print(f" DT Status:         {dt_label}")
    print(f" ROM Ships Euicc:   {rom_label}")
    print(f"{C['CYAN']}----------------------------------------------------------{C['RESET']}")


def interactive_menu(rom_root: str, device_tree: Optional[str]):
    while True:
        print_banner(rom_root, device_tree)
        print("  [1] Include EuiccGoogle in device tree PRODUCT_PACKAGES (Apply)")
        print("  [2] Revert EuiccGoogle from device tree PRODUCT_PACKAGES (Remove)")
        print("  [3] Toggle EuiccGoogle inclusion")
        print("  [4] Show Full Status Details")
        print("  [5] Search Current ROM Source for Google Euicc")
        print("  [6] Exit")
        print(f"{C['CYAN']}----------------------------------------------------------{C['RESET']}")
        try:
            choice = input(f"{C['BOLD']}Select an option [1-6]: {C['RESET']}").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            sys.exit(0)

        if choice == "1":
            apply_patch(rom_root, device_tree, interactive=True)
        elif choice == "2":
            revert_patch(rom_root, device_tree)
        elif choice == "3":
            toggle_patch(rom_root, device_tree, interactive=True)
        elif choice == "4":
            print_status(rom_root, device_tree)
        elif choice == "5":
            scan = scan_rom_for_euicc(rom_root, device_tree)
            print_search_report(rom_root, device_tree, scan)
        elif choice == "6" or choice.lower() in ("q", "quit", "exit"):
            print("Bye!")
            sys.exit(0)
        else:
            print(f"{C['RED']}Invalid option. Please choose 1-6.{C['RESET']}")

        try:
            input(f"{C['YELLOW']}Press Enter to continue...{C['RESET']}")
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            sys.exit(0)


def main():
    global C
    parser = argparse.ArgumentParser(
        description="Manage EuiccGoogle in the device tree PRODUCT_PACKAGES and search current ROM source for Google eSIM."
    )
    parser.add_argument(
        "-a", "--apply", "--enable", "--add", dest="apply", action="store_true",
        help="Add EuiccGoogle to device tree PRODUCT_PACKAGES"
    )
    parser.add_argument(
        "-r", "--revert", "--disable", "--remove", dest="revert", action="store_true",
        help="Revert/remove EuiccGoogle from device tree PRODUCT_PACKAGES"
    )
    parser.add_argument(
        "-t", "--toggle", action="store_true",
        help="Toggle EuiccGoogle inclusion in device tree PRODUCT_PACKAGES"
    )
    parser.add_argument(
        "-s", "--status", action="store_true",
        help="Show device tree status and ROM inclusion summary"
    )
    parser.add_argument(
        "--search", action="store_true",
        help="Scan current ROM source tree for Google Euicc packages, modules, permissions, and flags"
    )
    parser.add_argument(
        "--device", type=str, default=None,
        help="Path to device tree (default: auto-detect device/*/* defining EuiccGoogle)"
    )
    parser.add_argument(
        "--rom-root", type=str, default=None,
        help="Override ROM root directory (default: directory containing this script)"
    )
    parser.add_argument(
        "-f", "--force", action="store_true",
        help="Apply even if ROM source already ships Google Euicc"
    )
    parser.add_argument(
        "--no-color", action="store_true",
        help="Disable ANSI color output"
    )

    args = parser.parse_args()
    if args.no_color:
        C = _init_colors(False)

    rom_root = resolve_rom_root(args.rom_root)
    device_tree = find_device_tree(rom_root, args.device)

    if args.search:
        scan = scan_rom_for_euicc(rom_root, device_tree)
        print_search_report(rom_root, device_tree, scan)
    elif args.apply:
        ok = apply_patch(rom_root, device_tree, force=args.force, interactive=False)
        sys.exit(0 if ok else 1)
    elif args.revert:
        ok = revert_patch(rom_root, device_tree)
        sys.exit(0 if ok else 1)
    elif args.toggle:
        ok = toggle_patch(rom_root, device_tree, force=args.force, interactive=False)
        sys.exit(0 if ok else 1)
    elif args.status:
        print_status(rom_root, device_tree)
    else:
        interactive_menu(rom_root, device_tree)


if __name__ == "__main__":
    main()
