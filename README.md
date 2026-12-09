# NoticeDeck

**Get the update. Skip the group chat.**

![NoticeDeck’s General feed in dark mode, showing campus club announcements](docs/notice-deck-general.png)

NoticeDeck is a notice feed for teams and communities. Share a link or QR code so people can read announcements without joining a chat or creating an account. Only people who publish need to sign in. PWA push notifications are planned, so readers can opt in to phone alerts without installing a native app.

[Explore the demo examples](https://itsnoted.github.io/NoticeDeck/demo/) · [Preview the admin grid](https://itsnoted.github.io/NoticeDeck/demo/admin/)

## Features

**For readers**
- Browse each deck without an account, follow it with its RSS icon, or share an individual notice.
- See pinned notices and relative timestamps.
- Switch between dark and light themes.

**For admins**
- Manage decks from a grid that shows each deck’s notice count and latest post.
- Publish or pin a notice to a specific deck with the destination shown in the composer.
- Turn RSS on or off per deck, or add a shared password. Decks are public by default.
- Download a printable PDF or PNG flyer with a QR code for any deck.
- Change the site name and icon in Site Settings. First sign-in requires a one-time setup code and a new password.

**Not available yet:** Real push notifications and subscriptions. The demo shows the opt-in design without asking for permission.

## Run with Docker

```sh
git clone https://github.com/ItsNoted/NoticeDeck.git
cd NoticeDeck
docker compose up --build -d
```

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

The public board starts with **General**. Add a deck from the admin grid for any group that needs its own feed. Use the **New notice** link on that deck’s card to publish to it. When you have more than one deck, visitors can switch between feeds without signing in.

Renaming a deck updates its URL slug. Older deck links redirect, and the deck keeps its notification channel ID. You can rename the default deck, but you can’t delete it. If you delete another deck, its notices move to the default deck and keep their original links.

### QR flyers

Open **Settings** on a deck card to download its flyer as a PDF for printing or a PNG for sharing. The QR code contains only the deck link. If the deck is protected, share the password separately.

By default, flyers use the NoticeDeck address open in the browser. If you sign in through a private address but people should use a different URL, set `NOTICEDECK_PUBLIC_URL` to the public HTTPS address before making flyers. Scan a test print to make sure it opens the right deck.

### Deck RSS

Public decks offer RSS by default. In the admin grid, open a deck’s **Settings** to turn off its RSS feed without hiding the board. The feed icon disappears and its URL stops serving notices. Password protection always turns off RSS access, even if RSS is enabled in settings.

### Deck passwords

Existing and new decks are public unless an admin sets a password. Open **Settings** on the deck card in the admin grid. Readers use a separate NoticeDeck password screen, with no account needed. Use HTTPS when readers enter a password over the network.

A protected deck’s notices also require its password at their direct links. RSS is unavailable for that deck. Removing the password makes its notices public again. A protected deck with notices can’t be deleted while locked, so those notices can’t accidentally move to a public deck. Protection does not erase copies someone already saved while the deck was public.

### HTTPS and phone notifications

The public feed can be read over ordinary HTTP on a trusted LAN. **Web Push requires HTTPS on the address people actually open on their phones.** An HTTP LAN URL is not a suitable push setup, even if it loads the feed. On iPhone, people must also [add the site to their Home Screen and allow notifications](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/).

The header bell shows the deck choices and explains phone setup. Decks have separate channel IDs, but delivery and live subscriptions are not implemented yet. The public feed and admin publishing work without a push service.

When Web Push is added, tapping an alert will open the original notice on the web, not the feed. The notification shows a short preview; the permanent notice page contains the complete message and is readable without an account.

## Site branding

Sign in as admin and open **Site Settings** above the deck grid. Change the site name or upload an icon, then save. The icon appears in the header and browser tab. You can switch back to the default icon from the same page.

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


## Temporary design preview

The Pages site is a read-only preview rendered from the app templates with fictional notices. It does not publish notices, ask for notification permission, or subscribe visitors. Run `python -m scripts.build_pages_preview` to generate the preview in `dist/pages-preview`. With GitHub Actions selected as the Pages source, merges to `main` rebuild and deploy it automatically.
