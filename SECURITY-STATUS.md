# Security status

**Checked:** 2026-12-20 (Eastern)

**Revision reviewed:** `main@89c1f1e77424ee37135d283ad7e00b44b002c18b`

Gitleaks found no candidates in 165 reachable commits. Semgrep scanned 78 files; it produced 29 rule matches and 24 parser diagnostics, so the source scan is not a clean bill of health. Trivy scanned the isolated image built for this revision: 38 Python packages, no Python advisories, and 202 Debian advisory entries across the base. The refreshed database listed no fixed version for those Debian entries.

No application patch was confirmed in this review. No running instance was changed or deployed.
