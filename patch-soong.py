#!/usr/bin/env python3
"""
patch-soong.py

A tool to patch AOSP / Evolution X build/soong to forward Go runtime memory
and thread limit environment variables (GOMEMLIMIT, GOGC, GOMAXPROCS, MALLOC_ARENA_MAX)
to soong_build, preventing OOM killer termination on systems with <= 16GB RAM.

Usage:
  python3 patch-soong.py            (interactive menu)
  python3 patch-soong.py --apply    (apply the patch)
  python3 patch-soong.py --revert   (revert the patch)
  python3 patch-soong.py --status   (check if patch is applied)
"""

import sys
import os
import argparse

# ANSI color codes
CYAN = "\033[96m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
BOLD = "\033[1m"
RESET = "\033[0m"

ROM_ROOT = os.path.dirname(os.path.abspath(__file__))
SOONG_GO = os.path.join(ROM_ROOT, "build", "soong", "ui", "build", "soong.go")

PATCH_MARKER = 'for _, envVar := range []string{"GOMEMLIMIT", "GOGC", "GOMAXPROCS", "MALLOC_ARENA_MAX"}'

PATCH_SNIPPET = """\tfor _, envVar := range []string{"GOMEMLIMIT", "GOGC", "GOMAXPROCS", "MALLOC_ARENA_MAX"} {
\t\tif val, ok := config.Environment().Get(envVar); ok {
\t\t\tinvocationEnv[envVar] = val
\t\t}
\t}
"""

TARGET_ANCHOR = "\tinvocationEnv := make(map[string]string)\n"


def is_patch_applied() -> bool:
    if not os.path.isfile(SOONG_GO):
        return False
    with open(SOONG_GO, "r", encoding="utf-8") as f:
        return PATCH_MARKER in f.read()


def apply_patch():
    print(f"\n{YELLOW}==> Applying Soong memory limit forwarding patch...{RESET}")
    if not os.path.isfile(SOONG_GO):
        print(f"  {RED}Error: File not found: {SOONG_GO}{RESET}")
        return False

    with open(SOONG_GO, "r", encoding="utf-8") as f:
        content = f.read()

    if PATCH_MARKER in content:
        print(f"  {GREEN}[*] Patch is already applied in: {os.path.relpath(SOONG_GO, ROM_ROOT)}{RESET}\n")
        return True

    if TARGET_ANCHOR not in content:
        print(f"  {RED}[!] Error: Anchor 'invocationEnv := make(map[string]string)' not found in {SOONG_GO}{RESET}")
        return False

    new_content = content.replace(TARGET_ANCHOR, TARGET_ANCHOR + PATCH_SNIPPET, 1)

    with open(SOONG_GO, "w", encoding="utf-8") as f:
        f.write(new_content)

    print(f"  {GREEN}[+] Successfully patched: {os.path.relpath(SOONG_GO, ROM_ROOT)}{RESET}")
    print("      soong_build will now respect GOMEMLIMIT, GOGC, GOMAXPROCS, and MALLOC_ARENA_MAX.\n")
    return True


def revert_patch():
    print(f"\n{YELLOW}==> Reverting Soong memory limit forwarding patch...{RESET}")
    if not os.path.isfile(SOONG_GO):
        print(f"  {RED}Error: File not found: {SOONG_GO}{RESET}")
        return False

    with open(SOONG_GO, "r", encoding="utf-8") as f:
        content = f.read()

    if PATCH_MARKER not in content:
        print(f"  {YELLOW}[*] Patch is not currently applied in: {os.path.relpath(SOONG_GO, ROM_ROOT)}{RESET}\n")
        return True

    new_content = content.replace(PATCH_SNIPPET, "")

    with open(SOONG_GO, "w", encoding="utf-8") as f:
        f.write(new_content)

    print(f"  {GREEN}[+] Successfully reverted patch in: {os.path.relpath(SOONG_GO, ROM_ROOT)}{RESET}\n")
    return True


def print_status():
    applied = is_patch_applied()
    status_str = f"{GREEN}{BOLD}APPLIED{RESET}" if applied else f"{YELLOW}{BOLD}NOT APPLIED{RESET}"
    print(f"\n{BOLD}=== Soong Memory Forwarding Patch Status ==={RESET}")
    print(f"Status: {status_str}")
    print(f"Target: {os.path.relpath(SOONG_GO, ROM_ROOT)}")
    print(f"File Exists: {'YES' if os.path.isfile(SOONG_GO) else 'NO'}")
    print(f"Forwarded Variables: GOMEMLIMIT, GOGC, GOMAXPROCS, MALLOC_ARENA_MAX\n")


def print_banner():
    applied = is_patch_applied()
    status_str = f"{GREEN}{BOLD}APPLIED{RESET}" if applied else f"{YELLOW}{BOLD}NOT APPLIED{RESET}"
    print(f"\n{BOLD}{CYAN}======================================================{RESET}")
    print(f"{BOLD}{CYAN}     Evolution X - Soong Memory Patch Tool            {RESET}")
    print(f"{BOLD}{CYAN}======================================================{RESET}")
    print(f" Current Status: {status_str}")
    print(f"{CYAN}------------------------------------------------------{RESET}")


def interactive_menu():
    while True:
        print_banner()
        print("  [1] Apply Patch (Forward GOMEMLIMIT / GOMAXPROCS to soong_build)")
        print("  [2] Revert Patch (Restore original soong.go)")
        print("  [3] Show Status Details")
        print("  [4] Exit")
        print(f"{CYAN}------------------------------------------------------{RESET}")
        try:
            choice = input(f"{BOLD}Select an option [1-4]: {RESET}").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            sys.exit(0)

        if choice == "1":
            apply_patch()
        elif choice == "2":
            revert_patch()
        elif choice == "3":
            print_status()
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


def main():
    parser = argparse.ArgumentParser(
        description="Patch build/soong to forward Go memory & thread limits to soong_build."
    )
    parser.add_argument(
        "-a", "--apply", action="store_true", help="Apply the memory limit patch to soong.go"
    )
    parser.add_argument(
        "-r", "--revert", action="store_true", help="Revert the memory limit patch from soong.go"
    )
    parser.add_argument(
        "-s", "--status", action="store_true", help="Show current patch status"
    )

    args = parser.parse_args()

    if args.apply:
        apply_patch()
    elif args.revert:
        revert_patch()
    elif args.status:
        print_status()
    else:
        interactive_menu()


if __name__ == "__main__":
    main()
