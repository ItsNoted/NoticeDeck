"""Render the temporary GitHub Pages preview using fictional, read-only content."""

import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from shutil import copytree
from urllib.parse import urlsplit

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape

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
        "Saturday’s trail cleanup starts at 10",
        (
            "The ground is still wet, so we’re starting an hour later. Meet at the north trailhead "
            "and bring gloves if you have them. We’ll have spare bags and grabbers."
        ),
        True,
        24,
    ),
    (
        2,
        "general",
        "The workshop is open again",
        "The shelving is finished and the workbench is back in place. Drop in during regular hours.",
        False,
        480,
    ),
    (
        3,
        "general",
        "Bring a mug to Thursday’s meetup",
        "We’ll have coffee and hot water by the front desk.",
        False,
        10800,
    ),
    (
        4,
        "general",
        "An easier way to find updates",
        "Anyone can read this board. You can also share a link to an individual notice.",
        False,
        172800,
    ),
    (
        5,
        "youth-group",
        "Bring a flashlight on Friday",
        "Meet at the hall at 6:30. We’ll walk the short loop if the weather holds.",
        False,
        300,
    ),
    (
        6,
        "choir",
        "Practice moved to the side room",
        "Use the east entrance at seven. Copies of the new music will be on the piano.",
        False,
        7200,
    ),
    (
        7,
        "youth-group",
        "Game night sign-ups are open",
        "Put your name on the sheet by Sunday. Bring a favorite board game if you have one.",
        False,
        93600,
    ),
    (
        8,
        "choir",
        "Pick up your spring music folder",
        "Folders are labeled on the shelf near the piano. Take yours home after practice.",
        False,
        183600,
    ),
)


def make_fixture():
    specs = (
        ("General", "general", "Updates for everyone."),
        ("Youth Group", "youth-group", "Meetups and activities for the youth group."),
        ("Choir", "choir", "Rehearsals and announcements for the choir."),
        ("Planning Team", "planning-team", ""),
    )
    decks = [
        {
            "id": i,
            "name": name,
            "slug": slug,
            "description": description,
            "channel": f"deck:{i}",
            "is_default": i == 1,
            "is_protected": slug == "planning-team",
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
    (OUTPUT / ".nojekyll").write_text("\n")
    for path in pages:
        validate(path)
    locked = OUTPUT / "decks/planning-team/index.html"
    assert "Protected deck" in locked.read_text()
    assert "application/rss+xml" not in locked.read_text()
    assert "For demonstration only." in locked.read_text()
    assert not (locked.parent / "rss.xml").exists()
    assert "For demonstration only." in index.read_text()
    assert "data-preview-cutoff-seconds" in index.read_text()
    print(f"Validated {len(pages)} static preview pages.")


if __name__ == "__main__":
    main()
