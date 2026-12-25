# Security status

**Checked:** 2026-12-25 (Eastern)

**Revision reviewed:** `main@00567ccaa2846360f621ee83b7888956fe8d7b91`

Gitleaks 8.30.1 scanned 108 reachable Git commits with zero candidates. Semgrep 1.189.0 (security-audit and secrets rules) scanned 81 files, yielding 13 reviewed signals and zero parser diagnostics. Trivy 0.77.0 (fresh December 25 database) scanned the source and published image `sha-a64d9d9ea18c5d0d2c2ab3a6f7a18b1f97091739` (38 Python and 87 Debian packages); the current revision is documentation-only. Debian reported 233 entries without listed fixes and the package index offers no upgrades. Pillow 13.0.0's CVE-2026-137940 awaits a released 13.1.0; the affected API is not used directly. 27 isolated deck-protection, branding and post-administration tests passed. No new actionable security patch confirmed. GitHub private security alerts were unavailable.

No running instance was changed or deployed.
