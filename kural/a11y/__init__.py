"""Accessibility audit reports (v2 Phase 9, docs/a11y-reports.md).

When Kural struggles with a page (a step drifts, a CAPTCHA forces a handoff, explore
mode can't find its way), it records which WCAG rules the page breaks, in words a site
owner can act on. Reports hold no personal data: rule-level results, a masked
accessibility tree and the URL path only. Admins share them by hand.
"""
