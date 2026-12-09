"""Render the temporary GitHub Pages preview using fictional, read-only content."""

import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from shutil import copytree
from urllib.parse import urlsplit

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape

from noticedeck.flyers import render_flyer
from noticedeck.rss import render_rss

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / "noticedeck"
OUTPUT = PROJECT / "dist/pages-preview"
REPO = "https://github.com/ItsNoted/NoticeDeck"
PAGES = "https://itsnoted.github.io/NoticeDeck/"

SAMPLES = (
    (
        1,
        "general",
        "Club fair moved to the Student Center",
        "The quad is waterlogged. Find us in the Student Center atrium from 4 to 6 p.m.",
        True,
        24,
    ),
    (
        2,
        "general",
        "The club room is open until 9 tonight",
        "Bring your student ID. The east entrance stays open after the front desk closes.",
        False,
        480,
    ),
    (
        3,
        "general",
        "Reserve a fall club table by Thursday",
        "The Student Activities desk has the sign-up sheet. One table per club for now.",
        False,
        10800,
    ),
    (
        4,
        "general",
        "Borrow a projector for your next meetup",
        "Check one out at the library desk and bring it back by noon the next day.",
        False,
        172800,
    ),
    (
        5,
        "game-club",
        "Friday game night is in Room 214",
        "Doors open at 6:30. There’s a beginner table, and you don’t need to bring a game.",
        False,
        300,
    ),
    (
        6,
        "film-club",
        "Thursday’s screening starts at 7",
        "Meet in the library screening room. Use the west entrance after 6:30.",
        False,
        7200,
    ),
    (
        7,
        "game-club",
        "Two seats opened up for Saturday’s tournament",
        "Sign up at the front desk by Friday at noon. First-timers are welcome.",
        False,
        93600,
    ),
    (
        8,
        "film-club",
        "Pitch a short film for the student showcase",
        "Bring a one-paragraph idea to our next meeting. You don’t need a finished script.",
        False,
        183600,
    ),
)


def make_fixture():
    specs = (
        ("General", "general", "Campus events and shared club updates."),
        ("Game Club", "game-club", "Game nights, open seats, and campus tournaments."),
        ("Film Club", "film-club", "Screenings and student film projects."),
        ("Club Officers", "club-officers", ""),
    )
    decks = [
        {
            "id": i,
            "name": name,
            "slug": slug,
            "description": description,
            "channel": f"deck:{i}",
            "is_default": i == 1,
            "is_protected": slug == "club-officers",
            "rss_enabled": True,
            "notice_count": 0,
            "latest_post": None,
        }
        for i, (name, slug, description) in enumerate(specs, 1)
    ]
    by_slug = {deck["slug"]: deck for deck in decks}
    now = datetime(2026, 12, 9, tzinfo=UTC)
    posts = []
    ages = {}
    for key, slug, title, body, pinned, seconds in SAMPLES:
        date = (now - timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
        deck = by_slug[slug]
        if deck["is_protected"]:
            raise ValueError("Do not publish sample posts from a protected deck")
        size, unit = next(
            (n, u) for n, u in ((86400, "d"), (3600, "h"), (60, "m"), (1, "s")) if seconds >= n
        )
        post = {
            "id": key,
            "title": title,
            "body": body,
            "pinned": pinned,
            "created_at": date,
            "relative_time": f"{seconds // size}{unit} ago",
            "deck_id": deck["id"],
            "deck_slug": slug,
            "deck_name": deck["name"],
        }
        posts.append(post)
        deck["notice_count"] += 1
        ages[date] = seconds
        if deck["latest_post"] is None or date > deck["latest_post"]["created_at"]:
            deck["latest_post"] = post
    return decks, posts, ages


def preview_environment():
    base = (SOURCE / "templates/base.html").read_text()
    base = base.replace(
        '<meta name="viewport"',
        '<meta name="robots" content="noindex, nofollow">\n  <meta name="viewport"',
    )
    # This footer addition only exists on the design review site.
    base, count = re.subn(
        r"{% block footer_actions %}.*?{% endblock %}",
        '<span><a href="/admin">Admin preview</a> · Sample notices</span>',
        base,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise ValueError("The base template no longer has the preview footer insertion point")
    return Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"base.html": base}),
                FileSystemLoader(SOURCE / "templates"),
            ]
        ),
        autoescape=select_autoescape(("html",)),
    )


def relative_links(html, prefix, ages):
    def link(match):
        path = match[1]
        if path == "":
            return f'href="{prefix}"'
        if path == "admin" or path.startswith("admin/decks/"):
            path = "demo/" + path
        if not path.startswith("static/") and not path.endswith(".xml"):
            path = path.rstrip("/") + "/"
        return f'href="{prefix}{path}"'

    html = re.sub(r'href="/([^"#?]*)"', link, html)
    html = html.replace('src="/static/', f'src="{prefix}static/')
    for date, age in ages.items():
        html = html.replace(f'datetime="{date}"', f'datetime="{date}" data-preview-age="{age}"')
    return html.replace(
        "data-visit-feed",
        'data-visit-feed data-preview-cutoff-seconds="3600"',
        1,
    )


class PreviewHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "form":
            raise ValueError("Static preview must not include a live form")
        if tag in {"input", "select", "textarea"} and "disabled" not in fields:
            raise ValueError("Static preview must not include live inputs")
        if tag in {"a", "link", "script", "img"}:
            path = fields.get("href") or fields.get("src")
            if path and not path.startswith("#"):
                self.paths.append(path)


def validate(path):
    doc = path.read_text()
    assert 'class="brand-mark"' in doc and "Powered by NoticeDeck" in doc, path
    assert "static/icon.svg" in doc and "preview-team.svg" not in doc, path
    assert 'name="robots" content="noindex, nofollow"' in doc, path
    assert 'data-theme="dark"' in doc and 'id="theme-toggle"' in doc, path
    parser = PreviewHTML()
    parser.feed(doc)
    for link in parser.paths:
        if link == REPO:
            continue
        url = urlsplit(link)
        assert not url.scheme and not url.netloc and not link.startswith("/"), (path, link)
        local = (path.parent / url.path).resolve()
        assert local.is_relative_to(OUTPUT)
        assert local.is_file() or (local / "index.html").is_file(), (path, link)


def main():
    decks, posts, ages = make_fixture()
    for deck in decks:
        for file_type in ("pdf", "png"):
            deck[f"flyer_{file_type}_url"] = f"/static/flyers/{deck['slug']}.{file_type}"
    general = decks[0]
    env = preview_environment()
    common = {
        "design_preview": True,
        "demo_mode": True,
        "site_name": "NoticeDeck",
        "decks": decks,
        "default_deck": general,
    }

    def render(name, output, **context):
        path = OUTPUT / output / "index.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        prefix = "../" * len(Path(output).parts) or "./"
        html = env.get_template(name + ".html").render(**common, **context)
        path.write_text(relative_links(html, prefix, ages))
        return path

    def render_deck(deck, path):
        return render(
            "feed",
            path,
            deck=deck,
            active_deck=deck,
            posts=[p for p in posts if p["deck_id"] == deck["id"]],
        )

    def copy_assets():
        copytree(SOURCE / "static", OUTPUT / "static", dirs_exist_ok=True)
        path = OUTPUT / "static/relative-time.js"
        text = path.read_text()
        hook = ".map((element) => ({ element, date: new Date(element.dateTime) }))"
        assert hook in text
        path.write_text(
            text.replace(
                hook,
                """.map((element) => {
      const age = Number(element.dataset.previewAge);
      const date = Number.isFinite(age) ? new Date(Date.now() - age * 1000) : new Date(element.dateTime);
      element.dateTime = date.toISOString();
      return { element, date };
    })""",
            )
        )

    index = render_deck(general, "")
    pages = [
        index,
        render("notifications", "notifications"),
        render("admin", "demo/admin", renaming_deck=None, deleting_deck=None, error=None),
    ]
    for deck in decks:
        slug = deck["slug"]
        if deck["is_protected"]:
            pages.append(render("deck_unlock", f"decks/{slug}", deck=deck, active_deck=deck))
        else:
            pages.append(render_deck(deck, f"decks/{slug}"))
        pages.append(
            render(
                "composer",
                f"demo/admin/decks/{slug}",
                deck=deck,
                posts=[p for p in posts if p["deck_id"] == deck["id"]],
            )
        )
    for post in posts:
        deck = decks[post["deck_id"] - 1]
        pages.append(render("post", f"posts/{post['id']}", post=post, deck=deck, active_deck=deck))

    for deck in decks:
        if deck["is_protected"] or not deck["rss_enabled"]:
            continue
        slug = deck["slug"]
        relative = "" if deck["is_default"] else f"decks/{slug}/"
        dest = OUTPUT / relative / "rss.xml"
        fake_deck = {
            **deck,
            "description": "Fictional NoticeDeck demo notices. " + deck["description"],
        }
        dest.write_bytes(
            render_rss(
                fake_deck,
                [p for p in posts if p["deck_id"] == deck["id"]],
                feed_url=f"{PAGES}{relative}rss.xml",
                deck_url=f"{PAGES}{relative}",
                item_url=lambda pid: f"{PAGES}posts/{pid}/",
            )
        )

    copy_assets()
    for deck in decks:
        route = "" if deck["is_default"] else f"decks/{deck['slug']}/"
        for file_type, magic in (("pdf", b"%PDF-"), ("png", b"\x89PNG\r\n\x1a\n")):
            path = OUTPUT / deck[f"flyer_{file_type}_url"].lstrip("/")
            path.parent.mkdir(parents=True, exist_ok=True)
            data = render_flyer(
                name=deck["name"],
                url=PAGES + route,
                protected=deck["is_protected"],
                file_type=file_type,
            )
            assert data.startswith(magic), path
            path.write_bytes(data)
    # Keep earlier sample flyers and RSS subscriptions useful after the Game Club rename.
    old = OUTPUT / "decks/board-games"
    old.mkdir(parents=True, exist_ok=True)
    (old / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="robots" content="noindex, nofollow">'
        '<meta http-equiv="refresh" content="0; url=../game-club/">'
        '<title>Game Club · NoticeDeck</title>'
        '<p><a href="../game-club/">Continue to Game Club</a></p></html>'
    )
    (old / "rss.xml").write_bytes((OUTPUT / "decks/game-club/rss.xml").read_bytes())
    for file_type in ("pdf", "png"):
        folder = OUTPUT / "static/flyers"
        (folder / f"board-games.{file_type}").write_bytes(
            (folder / f"game-club.{file_type}").read_bytes()
        )
    (OUTPUT / ".nojekyll").write_text("\n")
    for path in pages:
        validate(path)
    locked = OUTPUT / "decks/club-officers/index.html"
    assert "Protected deck" in locked.read_text()
    assert "application/rss+xml" not in locked.read_text()
    assert "For demonstration only." in locked.read_text()
    assert not (locked.parent / "rss.xml").exists()
    assert "For demonstration only." in index.read_text()
    assert "data-preview-cutoff-seconds" in index.read_text()
    print(f"Validated {len(pages)} static preview pages.")


if __name__ == "__main__":
    main()
