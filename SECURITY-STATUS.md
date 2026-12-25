# Security status

**Checked:** 2026-12-24 (Eastern)

**Revision reviewed:** `main@a64d9d9ea18c5d0d2c2ab3a6f7a18b1f97091739`

Gitleaks 8.30.1 found zero candidates. Semgrep 1.190.0 scanned 83 files with 29 existing signals and 24 parser diagnostics. Trivy 0.77.0 (fresh December 24 database) scanned 37 resolved Python dependencies and the exact published revision's runtime (38 Python and 87 Debian packages). Debian reported 214 entries without listed fixes. Pillow 13.0.0 still has CVE-2026-137940; upstream identifies 13.1.0 as fixed, but PyPI does not yet offer it and source review found no direct use of the affected API. No new actionable application fix was confirmed.

No running instance was changed or deployed.
