# NoticeDeck

**Get the update. Skip the group chat.**

![NoticeDeck’s General feed in dark mode, showing campus club announcements](docs/notice-deck-general.png)

NoticeDeck is a notice feed for teams and communities. Share a link or QR code so people can read announcements without joining a chat or creating an account. Only people who publish need to sign in. With PWA push notifications enabled, readers can opt in to phone alerts without installing a native app.

[Explore the demo examples](https://itsnoted.github.io/NoticeDeck/demo/) · [Preview the Decks tab](https://itsnoted.github.io/NoticeDeck/demo/admin/) · [Read the Noted article](https://fossfeed.com/noted/noticedeck)

## Features

**For readers**
- Browse each deck without an account, follow it with its RSS icon, or share an individual notice.
- See pinned notices and relative timestamps.
- Switch between dark and light themes.

**For admins**
- Manage decks from a directory that shows each deck’s notice count and latest post. Admin uses a sidebar on desktop and top tabs on mobile.
- Publish or pin a notice to a specific deck. Edit it without changing its link, or delete it with confirmation.
- Turn RSS on or off per deck, or add a shared password. Decks are public by default.
- Download a printable PDF or PNG flyer with a QR code for any deck.
- Change the site name and icon in Site Settings. First sign-in requires a one-time setup code and a new password.

The GitHub Pages demo is read-only. It does not accept subscriptions, save settings, or send notifications.

## Run with Docker

Save this as `compose.yaml`:

```yaml
services:
  noticedeck:
    image: ghcr.io/itsnoted/noticedeck:latest
    ports:
      - "8080:8080"
    environment:
      NOTICEDECK_COOKIE_SECURE: "true"
    volumes:
      - noticedeck-data:/data
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    restart: unless-stopped

volumes:
  noticedeck-data:
```

Start NoticeDeck:

```sh
docker compose up -d
```

The published image is available at `ghcr.io/itsnoted/noticedeck:latest` (Linux AMD64). To update, run `docker compose pull && docker compose up -d`. Your data stays in the named volume.

If you prefer building from source, clone this repository and run `docker compose up --build -d` using its source-build `compose.yaml`.

On the Docker host, open `http://localhost:8080`. From another device on the same network, replace `localhost` with the Docker host's LAN address, for example `http://192.168.1.10:8080`. The app listens on `0.0.0.0:8080` and Compose publishes port 8080 on all IPv4 interfaces. `0.0.0.0` is a listen address, not the address to type into a browser. Use your host firewall to limit direct access; don't forward this HTTP port from your router.

The named volume holds the SQLite database and first-run setup details. Back it up as a unit with the app stopped, or use SQLite's online backup tooling. Don't run `docker compose down -v` unless you intend to delete the data.

### First admin login

1. Read the private, one-time setup code on the Docker host:

   ```sh
   docker compose exec noticedeck cat /data/setup-code.txt
   ```

2. Open `/login` and enter **NoticeDeck** for both the username and the temporary password, plus the setup code. Keep the code private.
3. Set a new password of at least 10 characters before you can publish. The temporary password and setup code stop working after the change.

Keep secure session cookies enabled on a networked installation. Use an **HTTPS** reverse proxy for admin access from another device. For local development only, you can set `NOTICEDECK_COOKIE_SECURE=false` and bind the dev server to loopback.

### Decks

The public board starts with **General**. Use **Add deck** in the **Decks** tab for any group that needs its own feed. Open a deck from the category list in the **Notices** tab. Use **New notice** to publish or **Edit or delete** beside a published notice. When you have more than one deck, visitors can switch between feeds without signing in.

Renaming a deck updates its URL slug. Older deck links redirect, and the deck keeps its notification channel ID. You can rename the default deck, but you can’t delete it. If you delete another deck, its notices move to the default deck and keep their original links.

### QR flyers

Open **Settings** in the deck’s row to download its flyer as a PDF for printing or a PNG for sharing. The QR code contains only the deck link. If the deck is protected, share the password separately.

By default, flyers use the NoticeDeck address open in the browser. If you sign in through a private address but people should use a different URL, set `NOTICEDECK_PUBLIC_URL` to the public HTTPS address before making flyers. Scan a test print to make sure it opens the right deck.

### Deck RSS

Public decks offer RSS by default. In the Decks tab, open a deck’s **Settings** to turn off its RSS feed without hiding the board. The feed icon disappears and its URL stops serving notices. Password protection always turns off RSS access, even if RSS is enabled in settings.

### Deck passwords

Existing and new decks are public unless an admin sets a password. Open **Settings** in the deck’s row in the Decks tab. Readers use a separate NoticeDeck password screen, with no account needed. Use HTTPS when readers enter a password over the network.

A protected deck’s notices also require its password at their direct links. RSS is unavailable for that deck. Removing the password makes its notices public again. A protected deck with notices can’t be deleted while locked, so those notices can’t accidentally move to a public deck. Protection does not erase copies someone already saved while the deck was public.

### HTTPS and phone notifications

The public feed can be read over ordinary HTTP on a trusted LAN. **Web Push requires HTTPS on the address people actually open on their phones.** An HTTP LAN URL is not a suitable push setup, even if it loads the feed. On iPhone, people must also [add the site to their Home Screen and allow notifications](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/).

1. Open the board over HTTPS and sign in as admin. In the **Push** tab, enter a contact email and choose **Set up and enable**. NoticeDeck stores its push keys in your data volume. The contact address goes to the browser’s push provider, not other readers.
2. Open the header bell on the device you want to test, go to **Phone alerts**, and opt in to a public deck or an unlocked protected deck that allows alerts. On iPhone or iPad, do this from the Home Screen app.
3. On that same device, open **Admin → Push** and choose **Send test to this device**. Check that the notification appears.

#### Who delivers the alerts?

To schedule a notice, set **Publish at** on the new notice form. The time uses your
browser’s time zone. Edit or cancel a pending notice from the deck’s **Notices** page.
If the server is offline at the scheduled time, it publishes soon after restart.
Choose **Post to deck only** to publish without a push alert. **Send a phone alert**
is selected by default and follows the deck’s alert policy at publication.

NoticeDeck uses [standard Web Push](https://web.dev/articles/push-notifications-how-push-works), not text messages. When someone opts in, their browser gives your NoticeDeck server a subscription for that device. When you publish an alert, your server sends the encrypted short message to the push service selected by that browser. On iPhone and iPad, that's [Apple Push Notification service](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/). The device can show the alert even when the board isn't open.

Your server keeps the notices, subscriptions, and push keys. There's no hosted NoticeDeck relay, SMS account, or separate push API key to configure. Your server does need outbound HTTPS access to the browser push services. [Provider acceptance](https://www.rfc-editor.org/rfc/rfc8030.html#section-5) means the service took the message, not that the phone displayed it.

Public decks can send the short alert text. For protected decks, open **Decks → Settings → Phone alerts** to keep alerts off (the default), send a generic “New notice,” or include the short message. Short messages can appear on a lock screen. Alerts don’t include the deck name or full notice details. Readers must unlock a protected deck before opting in. The alert opens the original notice and still requires a valid unlock. Changing or removing the deck password or changing its alert format clears that deck’s subscriptions; readers can subscribe again if it’s enabled. General delivery can still be paused in **Push**.

Edits don’t send a second alert. Delivery is best effort with no queued retries, and turning off future delivery can’t recall notifications already sent. The board works without push.

## Site branding

Sign in as admin and open **Site Settings** above the deck grid. Change the site name or upload an icon, then save. The icon appears in the header and browser tab and is supplied for new Home Screen installs and web notifications. NoticeDeck uses the default icon when no custom icon is set. The browser and operating system decide which icon to show in notifications. If an existing Home Screen shortcut still shows the old icon after a change, remove that shortcut and add the site again.

Docker Compose can still supply starting defaults. Changes you save in Site Settings take precedence and persist in the data volume.

Set `NOTICEDECK_TEAM_NAME` to the display name (up to 64 characters). To show a logo, set `NOTICEDECK_TEAM_LOGO_FILE` to a local PNG, JPEG, or WebP file up to 512 KiB. Without a custom logo, the default mark stays in place.

For Docker Compose, put a readable `team-logo.png` next to `compose.yaml` and create `compose.override.yaml`:

```yaml
services:
  noticedeck:
    environment:
      NOTICEDECK_TEAM_NAME: Northbank Community
      NOTICEDECK_TEAM_LOGO_FILE: /run/noticedeck/team-logo.png
    volumes:
      - ./team-logo.png:/run/noticedeck/team-logo.png:ro
```

Run `docker compose up -d` to apply the override. The new name and logo show in the header, and NoticeDeck is credited in the footer.

## Local development

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
NOTICEDECK_COOKIE_SECURE=false uvicorn noticedeck.app:app --reload --host 127.0.0.1 --port 8080
```

In another terminal, run `python -m pytest` and `ruff check .`. Local data is written to `./data` by default; set `NOTICEDECK_DATA_DIR` to use a different directory.

## Project layout

- `noticedeck/`: application setup, storage, authentication, and route modules.
- `noticedeck/templates/`: server-rendered public and publishing pages.
- `noticedeck/static/`: CSS, icons, and small JavaScript enhancements.
- `tests/`: behavior and regression tests.


## Roadmap

Checked items are available. Unchecked items are planned.

### Frontend

- [ ] **Public deck embeds:** Copy an embed code into an existing website to show selected notices from a public deck. Password-protected decks aren’t embeddable.
- [ ] **Tappable locations:** Add an optional venue or address to a notice and show a Directions button that opens the reader’s maps app.
- [ ] **Upcoming events calendar:** Let readers switch from a deck’s feed to a calendar of upcoming events, organized by the event date and time rather than when each notice was posted.

### Backend & admin

- [ ] **Notice corrections:** Optionally send a follow-up alert after editing a notice. Both alerts open the same, corrected notice.
- [x] **Scheduled notices:** Pick a date and time for a notice to appear and send its alert.
- [ ] **Deck-level publishing access:** Let people publish to their assigned decks without giving them full admin access.
- [ ] **Custom flyer builder:** Add a title, description, and optional details to a printable flyer. Save your logo and colors for reuse, while keeping the deck’s QR code front and center.
- [ ] **Notice expiration:** Set a time for a notice to leave the active feed and stop trying to deliver its alert.
- [x] **Push insights:** See opted-in browser or device subscriptions by deck, plus attempts, provider acceptances, failures, expired subscriptions, and browser-reported notification taps by notice. Admins see totals only. Provider acceptance is not device delivery, and taps are not read receipts.
- [ ] **Reusable notice templates:** Give each template an internal name and optional fill-in fields, then use it to draft a title, short alert, and optional details. Staff choose the deck separately and can edit the draft before sending.
- [ ] **Preview a push on your own phone:** Send a draft’s actual notification to your own subscribed device before publishing, without notifying the deck’s subscribers.
- [ ] **Temporary decks:** Give a short-lived event or project its own feed and QR code, then archive the deck without breaking links to past notices.

## Temporary design preview

The Pages site is a read-only preview rendered from the app templates with fictional notices. It does not publish notices, ask for notification permission, or subscribe visitors. Run `python -m scripts.build_pages_preview` to generate the preview in `dist/pages-preview`. With GitHub Actions selected as the Pages source, merges to `main` rebuild and deploy it automatically.
