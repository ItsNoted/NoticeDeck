# Security status

**Checked:** 2026-12-19 (Eastern)

**Revision reviewed:** `main@89c1f1e77424ee37135d283ad7e00b44b002c18b`

Gitleaks found no candidates in 164 reachable commits. Semgrep scanned 78 files; template/parser diagnostics and static rule matches limit blanket conclusions. Trivy scanned an isolated image built from the exact revision: 38 installed Python packages, no Python findings. The Debian base had 202 advisory entries; the updated scanner database reported no available fixed version for those entries. No repository patch was confirmed from this run.

No running instance was changed or deployed.
