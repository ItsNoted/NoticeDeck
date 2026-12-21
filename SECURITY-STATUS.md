# Security status

**Checked:** 2026-12-21 (Eastern)

**Revision reviewed:** `main@89c1f1e77424ee37135d283ad7e00b44b002c18b`

Gitleaks reported no candidates in the default-branch history scanned. Semgrep covered 78 files, with 29 rule matches and 24 parser diagnostics; those diagnostics limit source coverage. Trivy scanned the isolated image for this revision: no advisories across 38 Python packages, and 211 Debian advisory entries with no fixed version listed by the refreshed database.

No running instance was changed or deployed.
