# Platform links: TikTok draft upload, YouTube, X (design only, no deploy)

Status 2026-12-03. Nothing here calls an external API, spends money or posts.

## TikTok
- Today: identity link (user.info.basic), state RECONNECT_REQUIRED since 2026-11-27.
- Next: draft upload (video.upload) via the existing tiktok-inbox route. Needs owner consent per transfer, app sandbox review, owner renewal.
- Owner must open TikTok and publish each draft. Direct post is excluded for internal tools by TikTok guidelines.

## YouTube
- Today: read-only OAuth wired, not configured (client_id, client_secret, redirect_uri, config review missing).
- Next: add upload scope design (youtube.upload), private-first, owner consent per video. Needs a Google Cloud OAuth client in the owner's Google account.
- Quota: videos.insert costs 100 units per call against the default daily quota (Google docs).

## X
- Today: no code. Paid API per use (unverified, secondary sources). Needs owner approval for spend.
- Next, free: manual handoff (text ready to copy), same pattern as TikTok manual handoff. No API call until spend is approved.
