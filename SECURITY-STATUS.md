# Security status

**Checked:** 2026-12-26 (Eastern)

**Revision reviewed:** `main@00567ccaa2846360f621ee83b7888956fe8d7b91`

Gitleaks 8.30.1 scanned 103 commits with zero candidates. Semgrep 1.189.0 (security-audit and secrets rules) scanned 81 files, 13 unchanged signals, zero diagnostics. Trivy 0.77.0 used the fresh December 26 database to scan source and published image `sha-a64d9d9ea18c5d0d2c2ab3a6f7a18b1f97091739` (38 Python and 87 Debian packages); current revision is docs-only. Debian reports 233 entries without listed fixes; nine existing SQLite advisories were reclassified from unknown to medium, no new affected package/CVE pairs. Pillow 13.0.0 CVE-2026-137940 awaits a stable fix; no direct ImageMath use found. No new actionable application patch; private GitHub security alerts unavailable.

No running instance was changed or deployed.
