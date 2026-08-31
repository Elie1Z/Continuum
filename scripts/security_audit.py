"""Automated security audit script scanning codebase for exposed secrets, tokens, and personal credentials."""

import os
import re

SECRET_PATTERNS = [
    ("Google API Key", re.compile(r"AIza[0-9A-Za-z-_]{35}")),
    ("Google AI Studio Token", re.compile(r"AQ\.[0-9A-Za-z-_]{20,}")),
    ("Google OAuth Bearer Token", re.compile(r"ya29\.[0-9A-Za-z-_]+")),
    ("RSA / Service Account Private Key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")),
    ("Client Secret Pattern", re.compile(r'"client_secret":\s*"[A-Za-z0-9-_]{10,}"')),
]

IGNORED_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}
IGNORED_FILES = {"token.json", "credentials.json", "live_continuum_state.json", ".env"}


def audit_repository():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    findings = []
    files_scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS]
        for f in filenames:
            if f in IGNORED_FILES or f.endswith((".pyc", ".png", ".jpg", ".ico")):
                continue
            path = os.path.join(dirpath, f)
            rel_path = os.path.relpath(path, root)
            files_scanned += 1

            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as fp:
                    content = fp.read()
                    for label, pattern in SECRET_PATTERNS:
                        matches = pattern.findall(content)
                        if matches:
                            findings.append((rel_path, label, len(matches)))
            except Exception as e:
                pass

    print("=" * 60)
    print("CONTINUUM SECURITY AUDIT SCAN")
    print("=" * 60)
    print(f"Total files scanned: {files_scanned}")
    if findings:
        print(f"[!] Findings detected: {len(findings)}")
        for path, label, count in findings:
            print(f"  - {path}: {label} ({count} matches)")
    else:
        print("[OK] CLEAN: Zero exposed API keys, OAuth tokens, or private keys found.")
    print("=" * 60)
    return len(findings) == 0


if __name__ == "__main__":
    audit_repository()
