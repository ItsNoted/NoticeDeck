# Security status

**Checked:** 2026-12-23 (Eastern)

**Revision reviewed:** `main@89c1f1e77424ee37135d283ad7e00b44b002c18b`

Gitleaks reported zero candidates. Semgrep covered 78 files, with 29 existing signals and 24 parser diagnostics. Trivy inspected the exact isolated runtime (38 Python packages and 87 Debian packages). Pillow 13.0.0 has a newly published medium-severity advisory, CVE-2026-137940; no fixed package is published, and direct source review found no use of the affected API. Debian reported 214 entries without listed fixed versions. No new application patch was confirmed.

No running instance was changed or deployed.
