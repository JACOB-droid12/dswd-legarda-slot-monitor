# Security policy

Report vulnerabilities privately through GitHub Security Advisories in the repository's Security tab. Keep APPSHEET_SESSION_B64, session.json, Telegram tokens, and Discord webhook URLs out of public issues.

This monitor is alert-only. FORBIDDEN_CLICK_PATTERN blocks attempts to click targets labeled Save, Submit, or Confirm Appointment. The monitor never stores Google passwords or submits personal information.

- Keep .env and session.json local and gitignored.
- Export AppSheet sessions using a dedicated secondary Google account with no personal data.
- Rotate credentials and revoke exposed sessions promptly. See [the threat model](docs/THREAT_MODEL.md).
