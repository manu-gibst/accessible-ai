# Multi-user hosting: design

Date: 2026-12-10. Builds on `2026-12-10-contabo-hosting-design.md` (the app runs on Contabo, OpenRouter only).

## Goal

Let the owner invite friends and family. Each invited person gets a private workspace (photos, chats,
knowledge base) on the same server, signs in with a personal invite link, and can use the app at the
same time as everyone else. The owner pays for all OpenRouter usage.

## Decisions (from the owner)

- Audience: invited friends and family only. No open signup.
- Access: a personal invite link per person; each phone is remembered with a cookie. No passwords, no email.
- Cost: the owner pays, with no per-person limit. The admin page shows a per-person answer count so the owner can see where credit goes. A cap can be added later without a redesign.
- WhatsApp: owner only. Invitees get the answer on screen and a share link.
- The XIAO wearable camera is discontinued. The only camera is a phone.
- Approach A: one server process, one workspace per person.

## Non-goals

- Open registration, payments, passwords, email, per-person usage caps.
- Per-person AI provider or model choice (hosted mode offers OpenRouter only).
- Per-person WhatsApp (owner only).
- Cloud fallback in the Worker (`FALLBACK`): it is not configured and stays unconfigured. This design does not extend it.

## People, devices and tokens

| Thing | What it is | Lifetime |
|---|---|---|
| Owner / admin | The holder of the existing `ACCESSIBLE_AI_TOKEN` (the master token). Gets the owner workspace and the admin page. | Until the owner rotates it |
| Person | A named invitee with a workspace. | Until revoked or deleted |
| Invite link | `https://manu.wiphk.com/join/<invite>` for one person. | Single use, expires in 7 days |
| Device | One phone or browser that redeemed an invite or a pairing link. Holds a device cookie. | 180 days of inactivity, or until revoked |
| Pairing link | `https://manu.wiphk.com/pair/<code>`, created by a signed-in viewer to attach a camera phone to the same person. | Single use, expires in 10 minutes |

- Device cookie: `__Host-aai=<random 256-bit secret>`; `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`.
  The server stores only the SHA-256 of the secret. Invite and pairing codes are also stored as hashes.
- A device has a role: `viewer` (the app page) or `camera` (the phone camera page). A camera device can
  stream and capture only; it cannot read the gallery, knowledge base or settings.
- The master token still works as it does today (`?token=` or `Authorization: Bearer`), for the owner's
  own phones, the health check and `scripts/check_public_ws.py`. It maps to the owner workspace and is the
  only credential that can reach the admin page. Invitee links never carry a token in the URL.

## Storage

- Accounts live in one SQLite file, `/var/lib/accessible-ai/accounts.db` (Python stdlib `sqlite3`,
  WAL mode, `0600`). Tables: `users(id, name, created_at, revoked_at, answers_total)`,
  `devices(id, user_id, role, secret_hash, created_at, last_seen, revoked_at)`,
  `codes(hash, kind, user_id, role, expires_at, used_at)`, `usage(user_id, day, answers)`.
- Workspace data lives under `/var/lib/accessible-ai/users/<user_id>/` (`photos/`, `knowledge.json`).
  `<user_id>` is a random 12-character hex string, never a name. The owner's id is the fixed string `owner`.
- Migration, run once at startup and idempotent: if `/var/lib/accessible-ai/photos` or `knowledge.json`
  exists and `users/owner` does not, move them into `users/owner/` with `os.replace`. `whatsapp-auth/` and
  `whatsapp-recipients.json` stay where they are (owner only).
- Deleting a person revokes their devices and deletes their `users/<id>/` folder. This is one admin action
  with a confirmation.

## Server structure

Today `Application` holds all per-person state as instance attributes. That state moves into a
`Workspace` object; `Application` keeps only what is shared.

`Workspace` (new, `accessible_ai/workspace.py`) owns, per person:
`ResponseState`, `PhotoStore`, `KnowledgeBase`, the viewer, camera-phone and stream client sets, the
staged photo, the active camera request, the capture counter, the running AI job, and the live-check
busy set. The methods that touch that state (`submit`, `generate`, `generate_gallery`, `answer_chat`,
`broadcast_*`, `stage_camera`, `stream_control`, `camera_presence`, page checks) move onto it unchanged in
behaviour. `Application` keeps: the workspace registry (created on first use, one per person), the
`AccountStore`, the provider, the page checker, share-link lookup, and the global AI limiter.

Rules that follow from this:

1. **Identity comes from the handshake only.** `http_request` authenticates the cookie or master token and
   attaches `(user_id, device_id, role)` to the connection. Nothing in a message body can name another
   workspace. There is no message that takes a user id.
2. **Everything broadcast stays inside the workspace.** The shared `clients`, `preview_clients` and similar
   sets on `Application` are removed; every send goes through the connection's own workspace.
3. **Share links stay public by token.** `/share/<token>` searches the workspaces' photo stores for the
   token (a small, in-memory index kept up to date as photos complete). The share page and image do not
   reveal the owner's identity.
4. **Origin check.** Cookie authentication makes cross-site WebSocket hijacking possible, so a
   cookie-authenticated handshake must carry an `Origin` equal to the configured public URL
   (`--public-url`), else 403 (a missing `Origin` is also refused). Master-token connections are not
   Origin-checked: the token is not sent automatically by browsers, and scripts and the owner's LAN use
   need to keep working.
5. **Wearable removal.** The non-phone camera role, the `wearable` stream source, `capture_photo` and the
   `manual_camera_submit` wearable path are deleted. A non-viewer connection must register as a phone or
   it is closed.

## Concurrency

- One AI request at a time **per person** (the existing `ResponseState.begin()` guard, now per workspace).
- A global limit of 4 AI requests at once. A fifth gets "The server is busy. Try again in a moment." and
  nothing is queued.
- Each person's `capture_request` goes to that person's camera phone only. If a person has several camera
  phones connected, the most recently registered one is used.
- Live page-outline checks (OpenCV) are CPU work: the existing "drop frames while a check runs" rule stays,
  and a global limit of 2 concurrent live checks is added so a few streams cannot starve the server.
- Photo upload size limits are unchanged (10 MB, 25 megapixels, phones send at most 2048 px).

## Admin page

A new page at `/admin` (static, served by the Worker like the others). It asks for the master token, keeps
it in `sessionStorage` only, and talks to the server over a WebSocket opened at
`/ws?admin=1&token=<master token>`. The server accepts admin messages only on a connection
authenticated by the master token; a cookie device can never open one. Messages:

- `admin_list`: people with name, created, last seen, devices (role, created, last seen), answers today,
  answers total, photo count, disk used.
- `admin_create_user {name}`: returns the one-time invite link (shown once, with a copy button; no QR code).
- `admin_new_invite {user_id}`: a fresh invite for an existing person (for a replaced phone).
- `admin_revoke_device {device_id}`, `admin_revoke_user {user_id}`, `admin_delete_user {user_id}`.

Names are display labels only (1 to 40 characters, text-escaped everywhere they are shown).
Revoking closes that device's live connections immediately.

## Joining and pairing

- **Joining.** `/join/<invite>` serves a small page with one "Open Accessible AI" button. The invite is not
  consumed by loading the page, because link previews (WhatsApp, iMessage) fetch links automatically and
  would use it up. Tapping the button opens a WebSocket handshake to `/ws?join=<invite>`; the server redeems
  the invite there and sets the device cookie on the `101` response through websockets'
  `process_response` hook, then the page redirects to `/`.
- **Camera phone.** The app page's "Camera phone" panel asks the server for a pairing link
  (`/pair/<code>`, 10 minutes, single use) and shows it with a QR code. Opening it on the second phone
  works exactly like joining, but creates a `camera` device for the same person.
- The phone-camera page and the app page no longer read `?token=`. The existing `?token=` still works for
  the owner during the transition.
- The Worker stops deleting the `Cookie` header on the `/ws` proxy, and passes `Set-Cookie` back on the
  handshake response. Static pages are still served by the Worker with no authentication; they contain no
  data.

## Usage visibility

The server counts one answer per completed or failed AI request, per person per day (`usage` table), and
logs `answer user=<id>` with no content. The admin page shows today and total. No limit is enforced.
The owner has accepted that a leaked invite or a bug can spend credit; the mitigations are one-click
revoke of a person or phone, and the global limit of 4 concurrent AI requests.

## Logging and privacy

- Connection logs gain the workspace id and device id (random ids), never names, cookies, invite codes or
  image or answer content.
- Invite, pairing and device secrets are never logged and never stored in plain text.
- The owner can see each person's photo and answer counts and disk use, but the admin page has no way to
  view another person's photos or answers.

## Failure handling

- Expired, used or revoked invite or pairing link: the join page says so and offers no retry.
- Revoked device with a live socket: closed with a `1008` and a message; the page shows "Access was
  removed. Ask the owner for a new invite."
- A missing or corrupt `accounts.db`: the server refuses to start. It does not fall back to
  open access.
- If the master token is unset in hosted mode, the server refuses to start (already true).
- The health check keeps using the master token.

## Removing the wearable

Delete `firmware/`, `scripts/camera_usb_dashboard.py`, `scripts/camera_wifi_dashboard.py`,
`docs/soldered-usb-wearable.md`, `docs/temporary-usb-enclosure.md`, `docs/usb-wearable-layout.svg`, the
wearable parts of `deploy/cloud-fallback.mjs`, and the wearable options in the web UI, README and AGENTS.md.
The old XIAO specs and plans stay as history. Git history keeps everything deleted.

## Testing

- **Isolation (the key test):** two people connect at once. For each message type the server supports,
  assert that person B never receives a broadcast from A, cannot list, fetch, delete, like or submit A's
  photo ids, cannot see A's knowledge base, and that A's camera phone is the only recipient of A's capture
  request. Include photo ids guessed from A in B's session.
- Accounts: create, redeem (once only), expire, revoke device, revoke person, delete person (data folder
  removed), hash-only storage, cookie flags.
- Handshake: bad or missing cookie 401; wrong `Origin` 403; cookie with no `Origin` rejected; master token
  works; an invitee device cannot open the admin connection.
- Concurrency: per-person single request; global limit of 4; a busy message instead of a queue.
- Migration: existing photos and knowledge move to `users/owner/` once, and a second start changes nothing.
- Link-preview safety: a plain GET of `/join/<invite>` does not consume it.
- Web: the join page, admin page and pairing panel have unit and browser tests; the existing end-to-end
  hosted test is extended to two people.
- Public check on `manu.wiphk.com` after deploy with two real phones.

## Rollout

Deploy as before: copy the code to Contabo, restart `accessible-ai`, run the Worker deploy for the new
pages and the cookie pass-through. The owner's existing links keep working throughout. Rollback is the
previous Worker version and the previous service code; the owner's data moves back with one command
documented in the deploy README.

## Out of scope for this change (decide later)

Per-person usage caps, per-person WhatsApp, backups of `/var/lib/accessible-ai`, and an account-recovery
flow beyond the owner issuing a new invite.

## Amendments made while planning

- Origin check applies to cookie connections only (see Server structure rule 4).
- No QR code on the admin page.
- Without `--hosted` the PC app keeps its single-user mode (no accounts); all multi-user behaviour is active only in hosted mode, which now also requires `--public-url`.
