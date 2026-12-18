# Security status

**Checked:** 2026-12-18 (Eastern)

**Revision reviewed:** `main@23a6f877bb52d69a13a58739384311433ba7ee2d`

Gitleaks found no leaks in 151 commits. Semgrep checked 78 files; some templates parsed only partially. Trivy found high and critical Python advisories. Pillow and cryptography fixes merged in [#56](https://github.com/ItsNoted/NoticeDeck/pull/56) at `4191258382247eaf5e901fc9edd7d99dacb27342`. All 108 tests passed; a rescan of the patched image found no high or critical Python advisories. Debian base-image findings are still open. No deployment was performed.
