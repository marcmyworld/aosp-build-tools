#!/usr/bin/env python3
"""
manage-dialer.py

A script to manage dialer selection in Evolution X:
Switch between Google Dialer (GMS) and AOSP Dialer (stock AOSP).

Usage:
  python3 manage-dialer.py             (interactive menu)
  python3 manage-dialer.py --aosp      (switch to AOSP Dialer)
  python3 manage-dialer.py --google    (switch to Google Dialer)
  python3 manage-dialer.py --status    (show current dialer)
  python3 manage-dialer.py --toggle    (toggle between dialers)
"""

import sys
import os
import re
import argparse

# ANSI color codes
CYAN = "\033[96m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
BOLD = "\033[1m"
RESET = "\033[0m"

ROM_ROOT = os.path.dirname(os.path.abspath(__file__))

GMS_DIR = os.path.join(ROM_ROOT, "vendor", "gms")
GMS_MAKEFILES = [
    os.path.join(GMS_DIR, "gms_full.mk"),
    os.path.join(GMS_DIR, "gms_mini.mk"),
    os.path.join(GMS_DIR, "gms_pico.mk"),
]

GOOGLE_DIALER_DIR = os.path.join(
    GMS_DIR, "product", "packages", "privileged_apps", "GoogleDialer"
)
GOOGLE_DIALER_MK = os.path.join(GOOGLE_DIALER_DIR, "Android.mk")
GOOGLE_DIALER_MK_DISABLED = os.path.join(GOOGLE_DIALER_DIR, "Android.mk.disabled")


def check_prerequisites():
    if not os.path.isdir(GMS_DIR):
        print(f"{RED}Error: GMS vendor directory not found at {GMS_DIR}{RESET}")
        sys.exit(1)


def is_google_dialer_active() -> bool:
    """Returns True if Google Dialer is enabled, False if AOSP Dialer is active."""
    # Check if Android.mk exists (enabled) vs Android.mk.disabled
    mk_enabled = os.path.isfile(GOOGLE_DIALER_MK)
    
    # Check gms_full.mk
    full_mk = os.path.join(GMS_DIR, "gms_full.mk")
    gms_enabled = False
    if os.path.isfile(full_mk):
        with open(full_mk, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped.startswith("GoogleDialer"):
                    gms_enabled = True
                    break

    return mk_enabled and gms_enabled


def get_status_str() -> str:
    if is_google_dialer_active():
        return f"{GREEN}{BOLD}Google Dialer (GMS){RESET}"
    else:
        return f"{CYAN}{BOLD}AOSP Dialer (Lineage/AOSP){RESET}"


def switch_to_aosp():
    """Disables Google Dialer so the build includes AOSP Dialer."""
    print(f"\n{YELLOW}==> Switching to AOSP Dialer...{RESET}")

    # 1. Rename Android.mk to Android.mk.disabled
    if os.path.isfile(GOOGLE_DIALER_MK):
        os.rename(GOOGLE_DIALER_MK, GOOGLE_DIALER_MK_DISABLED)
        print(f"  [+] Renamed: {os.path.basename(GOOGLE_DIALER_MK)} -> Android.mk.disabled")
    elif os.path.isfile(GOOGLE_DIALER_MK_DISABLED):
        print("  [*] GoogleDialer Android.mk already disabled.")
    else:
        print(f"  {RED}[!] Warning: No GoogleDialer Android.mk found in {GOOGLE_DIALER_DIR}{RESET}")

    # 2. Remove GoogleDialer cleanly from GMS makefiles
    for mk_path in GMS_MAKEFILES:
        if not os.path.isfile(mk_path):
            continue
        with open(mk_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Remove GoogleDialer line cleanly without leaving any broken continuations or comments
        new_content, count = re.subn(
            r"^[ \t]*GoogleDialer[ \t]*\\?\r?\n",
            "",
            content,
            flags=re.MULTILINE,
        )
        if count > 0:
            with open(mk_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            print(f"  [+] Removed GoogleDialer from: {os.path.relpath(mk_path, ROM_ROOT)}")
        else:
            print(f"  [*] Already absent in: {os.path.relpath(mk_path, ROM_ROOT)}")

    print(f"\n{GREEN}{BOLD}Successfully switched to AOSP Dialer!{RESET}")
    print(f"Next build will compile and include {CYAN}packages/apps/Dialer{RESET}.\n")


def switch_to_google():
    """Enables Google Dialer (reverting back to GMS dialer)."""
    print(f"\n{YELLOW}==> Switching to Google Dialer...{RESET}")

    # 1. Restore Android.mk
    if os.path.isfile(GOOGLE_DIALER_MK_DISABLED):
        os.rename(GOOGLE_DIALER_MK_DISABLED, GOOGLE_DIALER_MK)
        print(f"  [+] Restored: Android.mk.disabled -> {os.path.basename(GOOGLE_DIALER_MK)}")
    elif os.path.isfile(GOOGLE_DIALER_MK):
        print("  [*] GoogleDialer Android.mk already enabled.")
    else:
        print(f"  {RED}[!] Warning: No GoogleDialer Android.mk found in {GOOGLE_DIALER_DIR}{RESET}")

    # 2. Restore GoogleDialer in GMS makefiles
    for mk_path in GMS_MAKEFILES:
        if not os.path.isfile(mk_path):
            continue
        with open(mk_path, "r", encoding="utf-8") as f:
            content = f.read()

        if re.search(r"^[ \t]*GoogleDialer[ \t]*\\?", content, flags=re.MULTILINE):
            print(f"  [*] Already active in: {os.path.relpath(mk_path, ROM_ROOT)}")
            continue

        if "GoogleRestorePrebuilt-v1054408" in content:
            new_content = re.sub(
                r"^([ \t]*)GoogleRestorePrebuilt-v1054408",
                r"\1GoogleDialer \\\n\1GoogleRestorePrebuilt-v1054408",
                content,
                count=1,
                flags=re.MULTILINE,
            )
            with open(mk_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            print(f"  [+] Restored GoogleDialer in: {os.path.relpath(mk_path, ROM_ROOT)}")
        else:
            print(f"  {RED}[!] Warning: GoogleRestorePrebuilt anchor not found in: {os.path.relpath(mk_path, ROM_ROOT)}{RESET}")

    print(f"\n{GREEN}{BOLD}Successfully switched to Google Dialer!{RESET}")
    print(f"Next build will include {GREEN}GoogleDialer{RESET} (overriding AOSP Dialer).\n")


def toggle_dialer():
    if is_google_dialer_active():
        switch_to_aosp()
    else:
        switch_to_google()


def print_banner():
    status = get_status_str()
    print(f"\n{BOLD}{CYAN}==============================================={RESET}")
    print(f"{BOLD}{CYAN}      Evolution X - Dialer Manager Tool        {RESET}")
    print(f"{BOLD}{CYAN}==============================================={RESET}")
    print(f" Current Active Dialer: {status}")
    print(f"{CYAN}-----------------------------------------------{RESET}")


def interactive_menu():
    while True:
        print_banner()
        print("  [1] Switch to AOSP Dialer (Disable Google Dialer)")
        print("  [2] Switch to Google Dialer (Revert / Enable Google Dialer)")
        print("  [3] Show Current Status Details")
        print("  [4] Exit")
        print(f"{CYAN}-----------------------------------------------{RESET}")
        try:
            choice = input(f"{BOLD}Select an option [1-4]: {RESET}").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            sys.exit(0)

        if choice == "1":
            switch_to_aosp()
        elif choice == "2":
            switch_to_google()
        elif choice == "3":
            print_status_details()
        elif choice == "4" or choice.lower() in ("q", "quit", "exit"):
            print("Bye!")
            sys.exit(0)
        else:
            print(f"{RED}Invalid option. Please choose 1, 2, 3, or 4.{RESET}")

        try:
            input(f"{YELLOW}Press Enter to continue...{RESET}")
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            sys.exit(0)


def print_status_details():
    print(f"\n{BOLD}=== Dialer Configuration Details ==={RESET}")
    print(f"Active Dialer: {get_status_str()}")
    print("\nFile status:")
    print(f"  - GoogleDialer Android.mk: {'PRESENT' if os.path.isfile(GOOGLE_DIALER_MK) else 'DISABLED'}")
    print(f"  - GoogleDialer Android.mk.disabled: {'PRESENT' if os.path.isfile(GOOGLE_DIALER_MK_DISABLED) else 'ABSENT'}")
    
    for mk in GMS_MAKEFILES:
        rel = os.path.relpath(mk, ROM_ROOT)
        if os.path.isfile(mk):
            with open(mk, "r", encoding="utf-8") as f:
                lines = [l.strip() for l in f if "GoogleDialer" in l]
            state = lines[0] if lines else "NOT FOUND"
            print(f"  - {rel}: {state}")
        else:
            print(f"  - {rel}: FILE MISSING")
    print()


def main():
    check_prerequisites()

    parser = argparse.ArgumentParser(
        description="Manage Dialer inclusion in Evolution X (Google Dialer vs AOSP Dialer)."
    )
    parser.add_argument(
        "-a", "--aosp", action="store_true", help="Switch to AOSP Dialer (disable Google Dialer)"
    )
    parser.add_argument(
        "-g", "--google", action="store_true", help="Switch to Google Dialer (revert/enable Google Dialer)"
    )
    parser.add_argument(
        "-s", "--status", action="store_true", help="Show current dialer configuration status"
    )
    parser.add_argument(
        "-t", "--toggle", action="store_true", help="Toggle between AOSP and Google Dialer"
    )

    args = parser.parse_args()

    if args.aosp:
        switch_to_aosp()
    elif args.google:
        switch_to_google()
    elif args.status:
        print_status_details()
    elif args.toggle:
        toggle_dialer()
    else:
        interactive_menu()


if __name__ == "__main__":
    main()
