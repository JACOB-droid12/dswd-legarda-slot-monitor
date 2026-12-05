# Threat model

## Architecture and trust boundaries

On the local workstation, export_session.py exports a Playwright session. The operator uploads APPSHEET_SESSION_B64 to GitHub Actions Secrets alongside TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, and DISCORD_WEBHOOK_URL. An ephemeral ubuntu-latest runner receives those secrets and uses Playwright to read Google AppSheet and send notifications through Telegram or Discord APIs.

## Session handling and rotation

APPSHEET_SESSION_B64 contains Playwright storage_state JSON with cookies and localStorage. Base64 provides encoding without encryption. In CI, monitor.py's load_storage_state decodes the secret in memory. The success log records the source name and the workflow supplies the state directly to the browser context. Use export_session.py --no-print-b64, or clear terminal history and scrollback if the value was displayed. Delete the local session.json after uploading the secret.

A redirect containing /account/login or accounts.google.com, or a visible Sign in button, triggers a normal-priority expiration alert. Every 14–30 days and immediately after suspected exposure, re-export the session, update APPSHEET_SESSION_B64, revoke prior sessions via Google Account Device Activity, and delete session.json.

## Exposure impact

- **AppSheet session.** A leaked export may grant access to DSWD AppSheet and any Google sessions represented by cookies in the browser context. Always export with a dedicated secondary Google account containing no personal data.
- **Notification credentials.** A leaked Telegram bot token or Discord webhook can enable spoofed alerts and spam. The monitor honors Telegram status requests only from the configured TELEGRAM_CHAT_ID. Rotate via BotFather or regenerate the Discord webhook. Notification HTTP errors can include request URLs, so treat failure logs as potentially sensitive.
- **Screenshots.** Authenticated GitHub users can download failure artifacts from public runs. One-day retention limits exposure. The dedicated account reduces the chance of capturing personal data.

## Automation and CI controls

safe_click checks target text, aria-label, and data-testid against the forbidden-click blocklist. Slot alerts require a Details header, a visible TIME SLOT field, the confirmed target office, and a live POST to /api/template/ returning HTTP 200. Workflows limit GITHUB_TOKEN to contents: read and checkout uses persist-credentials: false.
