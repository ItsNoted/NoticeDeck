"""Render the temporary GitHub Pages preview using fictional, read-only content."""

import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from shutil import copytree
from urllib.parse import urlsplit

from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, select_autoescape

from noticedeck.assets import stylesheet_urls, versioned_urls
from noticedeck.flyers import render_flyer
from noticedeck.rss import render_rss

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / "noticedeck"
OUTPUT = PROJECT / "dist/pages-preview"
DEMO_MOBILE_NAV = PROJECT / "scripts/demo_mobile_nav"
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
    (
        9,
        "book-club",
        "Book Club moved to the library’s Oak Room",
        "Same time on Thursday at 6:30. The Oak Room is upstairs, just past the group study desks.",
        True,
        720,
    ),
    (
        10,
        "book-club",
        "Three extra copies of Piranesi are at the desk",
        "Ask for the Book Club stack at the library’s front desk. You can borrow one with your student ID.",
        False,
        9500,
    ),
    (
        11,
        "book-club",
        "Thursday’s discussion stops at Part Three",
        "If you’re reading ahead, save the ending for next week. Bring a passage you’d like to talk about.",
        False,
        89000,
    ),
    (
        12,
        "book-club",
        "Book swap table opens Wednesday at noon",
        "Bring a book you’re happy to pass along or just come browse. We’ll be in the Student Center until 2.",
        False,
        182000,
    ),
    (
        13,
        "book-club",
        "Vote on next month’s read",
        "The shortlist is on the library noticeboard. Put a dot next to your pick by Friday afternoon.",
        False,
        263500,
    ),
    (
        14,
        "book-club",
        "First time at Book Club? Drop in Thursday",
        "No sign-up needed, and you don’t have to finish the book. We’ll open with a short recap.",
        False,
        357800,
    ),
    (
        15,
        "book-club",
        "This month we’re reading Piranesi",
        "We’ll read it in two parts over the next two Thursdays. Copies are on reserve at the library.",
        False,
        495600,
    ),
)


NEIGHBORHOOD_PATH = "examples/neighborhood"
NEIGHBORHOOD_SAMPLES = (
    (
        1,
        "neighborhood",
        "Saturday cleanup starts at 10",
        "Meet at the park shelter. We’ll have bags and gloves. An hour of help is plenty.",
        True,
        75,
    ),
    (
        2,
        "neighborhood",
        "Garden watering sign-up is open",
        "Pick a week on the clipboard by the garden gate. The hose is in the tool shed.",
        False,
        1800,
    ),
    (
        3,
        "neighborhood",
        "December meeting moved to the library",
        "Same time, 7 p.m. on Tuesday. Use the side entrance and look for the Oak Room.",
        False,
        10800,
    ),
    (
        4,
        "neighborhood",
        "Lost mittens are at the park shelter",
        "A pair of blue kids’ mittens was left by the swings. They’re on the shelter noticeboard.",
        False,
        172800,
    ),
)


ATHLETICS_PATH = "examples/athletics"
ATHLETICS_SAMPLES = (
    (
        1,
        "general",
        "Saturday games use the east entrance",
        "The main entrance is closed for maintenance. The east gate opens 30 minutes before play.",
        False,
        90,
    ),
    (
        2,
        "general",
        "Fall sports photos are ready to pick up",
        "Check in with the athletics office after school this week if you ordered a print.",
        False,
        4100,
    ),
    (
        3,
        "general",
        "No school today due to icy roads",
        "Buses won’t run, and after-school activities are canceled.",
        True,
        650,
    ),
    (
        4,
        "football",
        "Team bus leaves at 4:15 on Thursday",
        "Meet by the west lot by 4. Bring your equipment and a refillable water bottle.",
        False,
        7500,
    ),
    (
        5,
        "volleyball",
        "Volleyball practice moves indoors today",
        "Meet in the main gym at 4 instead of the outdoor courts. Bring indoor shoes.",
        True,
        340,
    ),
    (
        6,
        "volleyball",
        "JV match starts after the varsity game",
        "Warmups start as soon as the court clears. Plan to arrive by 5:30.",
        False,
        86000,
    ),
    (
        7,
        "general",
        "Winter sports forms are at the front office",
        "Pick one up before Friday if you missed the signup table. Return the signed form to the athletics office.",
        False,
        15300,
    ),
    (
        8,
        "general",
        "North lot closed during bus pickup",
        "Use the east lot after school today. The north lot reopens once the team buses leave.",
        False,
        83700,
    ),
    (
        9,
        "general",
        "Athletics office hours this week",
        "The office is open until 4:30 on Tuesday and Thursday for gear returns and registration questions.",
        False,
        265500,
    ),
    (
        10,
        "football",
        "Bring both jerseys to Friday’s game",
        "Pack your light and dark jerseys. Coaches will confirm which one to wear at warmups.",
        False,
        21800,
    ),
    (
        11,
        "football",
        "Film review starts at 3:45 tomorrow",
        "Head to the team room after school. This replaces the first half of the usual practice.",
        False,
        44200,
    ),
    (
        12,
        "football",
        "Away game pickup is at the east gate",
        "Families picking up after the away game should use the east gate, not the bus lane.",
        False,
        171000,
    ),
    (
        13,
        "volleyball",
        "Thursday open gym starts at 4:15",
        "The main gym opens after the final bell. Bring court shoes and check in with a coach at the door.",
        False,
        2750,
    ),
    (
        14,
        "volleyball",
        "Bring warmup shirts to the next match",
        "The team is taking a quick group photo before warmups. Plan to arrive ten minutes early.",
        False,
        118000,
    ),
    (
        15,
        "volleyball",
        "Saturday invitational bracket is posted",
        "Check the bracket by the gym entrance. The first Ravens match is on Court 2.",
        False,
        284900,
    ),
    (
        16,
        "theater",
        "Today’s rehearsal moved to the black box",
        "Meet at 3:45 by the side entrance. Bring your script and use the hall by the music rooms.",
        True,
        125,
    ),
    (
        17,
        "theater",
        "Friday’s show doors open at 6:30",
        "The performance starts at 7. Use the auditorium entrance on the west side of the building.",
        False,
        5100,
    ),
    (
        18,
        "theater",
        "Costume fittings are after school tomorrow",
        "Check the call sheet on the greenroom door for your slot. Plan for about 15 minutes.",
        False,
        29200,
    ),
    (
        19,
        "theater",
        "Set painting volunteers needed Thursday",
        "Meet backstage at 3:30 in clothes you can get paint on. No experience needed.",
        False,
        147600,
    ),
    (
        20,
        "theater",
        "Audition sides are in the drama room",
        "Pick up a short scene this week if you’d like to try out for the spring show.",
        False,
        254700,
    ),
    (
        21,
        "theater",
        "Playbill artwork submissions close Monday",
        "Drop off a sketch in the drama room by the last bell. The crew will pick a cover at Tuesday’s meeting.",
        False,
        456300,
    ),
)


VOLUNTEERS_PATH = "examples/volunteers"
VOLUNTEERS_SAMPLES = (
    (
        1,
        "general",
        "Food drive starts Saturday at 9",
        "Meet at the library loading bay. We’ll sort donations before the doors open at 10.",
        True,
        350,
    ),
    (
        2,
        "shifts",
        "Saturday sorting shift moved to noon",
        "The morning crew can keep its original time. This only affects the afternoon shift.",
        True,
        1100,
    ),
    (
        3,
        "shifts",
        "Two spots open on the Sunday pickup crew",
        "Meet at the usual loading bay at 2. Let the shift lead know if you can help.",
        False,
        86000,
    ),
)


RADIO_PATH = "examples/radio-club"
RADIO_DECKS = (
    ("Club News", "club-news", "Meetings, workshops, and club events."),
    ("Nets", "nets", "Schedules for on-air gatherings and check-ins."),
    ("Repeater Status", "repeater-status", "Service updates for the club’s repeaters."),
)
RADIO_SAMPLES = (
    (
        1,
        "club-news",
        "Saturday antenna workshop moved indoors",
        "Meet in the community center workshop at 10. Bring any connector you want help identifying.",
        True,
        520,
    ),
    (
        2,
        "club-news",
        "First radio? Bring it to the next meeting",
        "We’re setting aside the first half hour to help new operators get familiar with their radios.",
        False,
        28200,
    ),
    (
        3,
        "club-news",
        "Spring field day planning starts Thursday",
        "We’ll sketch out station layouts and talk about equipment people can lend.",
        False,
        186000,
    ),
    (
        4,
        "nets",
        "Tonight’s check-in net starts at 8",
        "We’re starting half an hour later than usual. New operators are welcome to check in.",
        True,
        260,
    ),
    (
        5,
        "nets",
        "Sunday’s simplex practice is still on",
        "We’ll compare who can hear each other without using the repeater. Start at 4 and keep check-ins short.",
        False,
        41200,
    ),
    (
        6,
        "nets",
        "Looking for a net control volunteer",
        "Take one Wednesday this month. Another operator can walk you through the roll call on your first night.",
        False,
        270000,
    ),
    (
        7,
        "repeater-status",
        "Hilltop repeater is back on the air",
        "The crew replaced the power supply this morning. Mention any unusual drops at the next club check-in.",
        True,
        1010,
    ),
    (
        8,
        "repeater-status",
        "Hillside repeater test window on Saturday",
        "Expect a brief interruption between 9 and 10 while the crew checks the backup battery.",
        False,
        63000,
    ),
    (
        9,
        "repeater-status",
        "Hilltop link audio is quieter than usual",
        "The repeater is still usable. The crew will check the link during the next maintenance visit.",
        False,
        149000,
    ),
)


TOWN_PATH = "examples/small-town"
TOWN_DECKS = (
    ("Library", "library", "Library hours, new books, and community programs."),
    (
        "Town Council",
        "town-council",
        "Council meeting notices, agendas, and public comment details.",
    ),
    (
        "Town Events",
        "town-events",
        "Public events, schedule changes, and things to do around town.",
    ),
)
TOWN_SAMPLES = (
    (
        1,
        "library",
        "Library opens at noon Thursday",
        "The building will open two hours late for a heating repair. The outside book return stays open.",
        True,
        610,
    ),
    (
        2,
        "library",
        "New books are on the front display",
        "Look for new mysteries and cookbooks by the front desk. Ask the desk to put a copy on hold.",
        False,
        10400,
    ),
    (
        3,
        "library",
        "Saturday story time moves to the meeting room",
        "Same 10:30 start. Use the main entrance; the meeting room is just past the returns desk.",
        False,
        92000,
    ),
    (
        4,
        "library",
        "Seed library is taking donations",
        "Bring clearly labeled vegetable or flower seeds to the circulation desk during regular hours.",
        False,
        189500,
    ),
    (
        5,
        "library",
        "Extra copies of this month’s reading pick",
        "There are four copies available at the desk. You can borrow one even if you aren’t attending the discussion.",
        False,
        365000,
    ),
    (
        6,
        "town-council",
        "Tuesday’s council meeting moves to Town Hall",
        "The meeting still begins at 7 p.m. Enter through the accessible side door on Willow Street.",
        True,
        2440,
    ),
    (
        7,
        "town-council",
        "Tuesday agenda includes the Riverside Park path",
        "The council will discuss resurfacing the path near the playground. A printed agenda is available at the clerk’s desk.",
        False,
        21300,
    ),
    (
        8,
        "town-council",
        "Sign up to speak during public comment",
        "The sign-in sheet opens 20 minutes before the meeting. Ask the clerk if you need help getting on the list.",
        False,
        122000,
    ),
    (
        9,
        "town-council",
        "Budget workshop set for next Monday",
        "The workshop starts at 6 p.m. in the Town Hall meeting room. Residents are welcome to attend.",
        False,
        263500,
    ),
    (
        10,
        "town-council",
        "Last month’s meeting minutes are available",
        "Read a paper copy in the Town Hall lobby or ask the clerk for one during office hours.",
        False,
        454000,
    ),
    (
        11,
        "town-events",
        "Saturday farmers market moves to the fire hall",
        "Same 9 a.m. opening. Use the side lot on Willow Street; the usual square is closed for repairs.",
        True,
        1520,
    ),
    (
        12,
        "town-events",
        "Winter lights walk starts at 5:30 Friday",
        "Meet at the fountain in Town Square. The route is a half-mile loop with cocoa at the finish.",
        False,
        15700,
    ),
    (
        13,
        "town-events",
        "Community craft fair adds a quiet hour",
        "Stop in between 9 and 10 before the music starts. The fair runs until 2 at the recreation hall.",
        False,
        72900,
    ),
    (
        14,
        "town-events",
        "Signups open for the town photo walk",
        "Meet at the covered bridge Sunday at 2. Bring any camera or just your phone.",
        False,
        212400,
    ),
    (
        15,
        "town-events",
        "Bring a mug to the holiday singalong",
        "The community choir starts at 6 on the Town Hall steps. Hot cider will be available while it lasts.",
        False,
        331200,
    ),
)


# Fictional organizations and original marks, used only by the static demo.
DEMO_BRANDS = {
    "town": (
        "Town of Fern Crossing",
        "#20392c",
        "#bcecc4",
        '<path d="m4 9 8-4 8 4H4Zm2 2v6m4-6v6m4-6v6m4-6v6M4 19h16"/>',
    ),
    "radio": (
        "Alder Signal Radio Club",
        "#233451",
        "#b9d9ff",
        (
            '<path d="M7 9a7 7 0 0 0 0 8m10-8a7 7 0 0 1 0 8M4.5 6.5a10 10 0 0 0 0 13'
            'm15-13a10 10 0 0 1 0 13M12 14v5m-2 0h4"/><circle cx="12" cy="11" r="2"/>'
        ),
    ),
    "campus": (
        "Cedar Vale College",
        "#123438",
        "#9df0df",
        '<path d="m4 10 8-4 8 4-8 4-8-4Zm3 2v4c2.7 2 7.3 2 10 0v-4m3-2v5"/>',
    ),
    "neighborhood": (
        "Maple Ridge HOA",
        "#402c18",
        "#ffcf83",
        '<path d="m3 11 6-5 6 5m-10-1v8h8v-8m-5 8v-4h2v4m5-8 2.5-2 3.5 3m-2-1v8h-3"/>',
    ),
    "athletics": (
        "Eastmark High Ravens",
        "#33244c",
        "#e0c5ff",
        (
            '<path d="M7 17c2-1 2.4-2.7 2.5-4.5C9.7 9.8 11.3 8 14 8c1.5 0 2.5.7 3 1.8l2 1.7-3 .7c-.8 2.6-2.8 4.8-6 4.8Z"/>'
            '<circle cx="14.8" cy="10.4" r=".65" fill="currentColor" stroke="none"/>'
        ),
    ),
    "volunteers": (
        "Riverbend Volunteers",
        "#402837",
        "#ffbbd9",
        '<path d="M12 20 4.7 12.7A4 4 0 0 1 10.4 7l1.6 1.6L13.6 7a4 4 0 0 1 5.7 5.7L12 20Z"/>',
    ),
}


def brand_icon(key):
    if key == "athletics":
        return "/static/demo-brands/eastmark-ravens-v2.webp"
    return f"/static/demo-brands/{key}.svg"


CAMPUS_DECKS = (
    ("General", "general", "Campus events and shared club updates."),
    ("Game Club", "game-club", "Game nights, open seats, and campus tournaments."),
    ("Film Club", "film-club", "Screenings and student film projects."),
    ("Book Club", "book-club", "Reading picks, discussions, and campus book swaps."),
    ("Club Officers", "club-officers", ""),
)


# One sample notice per board links to a related notice on that same board.
DEMO_NOTICE_LINKS = {
    "": (1, 3, "Reserve a club table"),
    NEIGHBORHOOD_PATH: (4, 1, "Saturday cleanup details"),
    ATHLETICS_PATH: (7, 9, "Athletics office hours"),
    VOLUNTEERS_PATH: (1, 2, "Updated sorting shift"),
    RADIO_PATH: (2, 1, "Antenna workshop details"),
    TOWN_PATH: (2, 5, "This month’s reading pick"),
}


def make_fixture(specs=CAMPUS_DECKS, samples=SAMPLES, *, board_path=""):
    linked_id, target_id, link_label = DEMO_NOTICE_LINKS[board_path]
    assert sum(sample[0] == linked_id for sample in samples) == 1
    assert sum(sample[0] == target_id for sample in samples) == 1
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
    for key, slug, title, body, pinned, seconds in samples:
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
            "link_url": f"/posts/{target_id}" if key == linked_id else "",
            "link_label": link_label if key == linked_id else "",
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
    for deck in decks:
        assert sum(post["pinned"] for post in posts if post["deck_id"] == deck["id"]) <= 1
    return decks, posts, ages


def feed_order(posts):
    return sorted(
        posts, key=lambda post: (post["pinned"], post["created_at"], post["id"]), reverse=True
    )


DEMO_FOOTER_CSS = PROJECT / "scripts/demo_footer.css"


def preview_environment():
    base = (SOURCE / "templates/base.html").read_text()
    base = base.replace(
        '<meta name="viewport"',
        '<meta name="robots" content="noindex, nofollow">\n  <meta name="viewport"',
    )
    # Keep the compact footer and its assets exclusive to the demo.
    footer_version = sha256(DEMO_FOOTER_CSS.read_bytes()).hexdigest()[:16]
    base = base.replace(
        "</head>",
        "{% if not gallery_demo|default(false) %}"
        f'<link rel="stylesheet" href="/static/demo-footer.css?v={footer_version}">'
        "{% endif %}</head>",
        1,
    )
    base = base.replace(
        '<footer class="site-footer">',
        '<footer class="site-footer{% if not gallery_demo|default(false) %}'
        ' demo-footer{% endif %}">',
        1,
    )
    base, count = re.subn(
        r"{% block footer_actions %}.*?{% endblock %}",
        "{% if not gallery_demo|default(false) %}"
        '<span class="demo-footer-actions"><a href="/demo/">Demo boards</a>'
        '<span class="demo-footer-divider"> · </span>'
        '<span class="demo-footer-sample">Sample notices</span></span>'
        "{% endif %}",
        base,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise ValueError("The base template no longer has the preview footer insertion point")
    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"base.html": base}),
                FileSystemLoader(SOURCE / "templates"),
            ]
        ),
        autoescape=select_autoescape(("html",)),
    )
    env.globals["css_urls"] = stylesheet_urls(SOURCE / "static")
    env.globals["script_urls"] = versioned_urls(SOURCE / "static", "*.js")
    return env


def relative_links(html, prefix, ages, board_path=""):
    def link(match):
        path = match[1]
        if path == "":
            return f'href="{prefix}{board_path + "/" if board_path else ""}{match[2] or ""}"'
        if board_path and (
            path in {"rss.xml", "notifications"} or path.startswith(("posts/", "decks/"))
        ):
            path = f"{board_path}/{path}"
        if path in {
            "admin",
            "admin/settings",
            "admin/push",
            "admin/notices",
            "admin/new-deck",
        } or path.startswith(("admin/decks/", "admin/notices/")):
            path = "demo/" + path
        if not path.startswith("static/") and not path.endswith(".xml"):
            path = path.rstrip("/") + "/"
        return f'href="{prefix}{path}{match[2] or ""}"'

    html = re.sub(r'href="/([^"#?]*)([?#][^"]*)?"', link, html)
    html = html.replace('src="/static/', f'src="{prefix}static/')
    for date, age in ages.items():
        html = html.replace(f'datetime="{date}"', f'datetime="{date}" data-preview-age="{age}"')
    return html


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
    assert "Powered by NoticeDeck" in doc, path
    assert ('class="brand-mark"' in doc and "static/icon.svg" in doc) or (
        'class="brand-logo"' in doc and "static/demo-brands/" in doc
    ), path
    assert "preview-team.svg" not in doc, path
    assert 'name="robots" content="noindex, nofollow"' in doc, path
    assert 'data-theme="dark"' in doc and 'id="theme-toggle"' in doc, path
    assert not any(
        marker in doc for marker in ("visit-marker", "data-visit-", "data-preview-cutoff")
    )
    parser = PreviewHTML()
    parser.feed(doc)
    for link in parser.paths:
        if link == REPO:
            continue
        url = urlsplit(link)
        assert not url.scheme and not url.netloc and not link.startswith("/"), (path, link)
        local = (path.parent / url.path).resolve()
        assert local.is_relative_to(OUTPUT)
        if not path.is_relative_to(OUTPUT / "demo/admin"):
            assert not local.is_relative_to(OUTPUT / "demo/admin"), (path, link)
        assert local.is_file() or (local / "index.html").is_file(), (path, link)


def main():
    decks, posts, ages = make_fixture()
    for deck in decks:
        deck["notices_url"] = f"/admin/notices/{deck['slug']}"
        for file_type in ("pdf", "png"):
            deck[f"flyer_{file_type}_url"] = f"/static/flyers/{deck['slug']}.{file_type}"
    general = decks[0]
    env = preview_environment()
    mobile_nav = env.from_string((DEMO_MOBILE_NAV / "nav.html").read_text())
    mobile_nav_assets = {
        extension: sha256((DEMO_MOBILE_NAV / f"nav.{extension}").read_bytes()).hexdigest()[:16]
        for extension in ("css", "js")
    }
    common = {
        "design_preview": True,
        "demo_mode": True,
        "site_name": "NoticeDeck",
        "team_name": DEMO_BRANDS["campus"][0],
        "team_logo_url": brand_icon("campus"),
        "decks": decks,
        "default_deck": general,
    }

    def render(name, output, *, board_path="", sample_ages=ages, **context):
        path = OUTPUT / output / "index.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        prefix = "../" * len(Path(output).parts) or "./"
        page_context = common | context
        html = env.get_template(name + ".html").render(**page_context)
        if name in {"feed", "post"}:
            html = html.replace(
                'content="width=device-width, initial-scale=1"',
                'content="width=device-width, initial-scale=1, viewport-fit=cover"',
                1,
            ).replace(
                "</body>", mobile_nav.render(feed_page=name == "feed", **page_context) + "</body>",
                1,
            ).replace(
                "</head>",
                f'  <link rel="stylesheet" href="/static/demo-mobile-nav.css'
                f'?v={mobile_nav_assets["css"]}">\n'
                f'  <script src="/static/demo-mobile-nav.js'
                f'?v={mobile_nav_assets["js"]}" defer></script>\n</head>',
                1,
            )
        path.write_text(relative_links(html, prefix, sample_ages, board_path))
        return path

    def render_deck(deck, path):
        return render(
            "feed",
            path,
            deck=deck,
            active_deck=deck,
            posts=feed_order(p for p in posts if p["deck_id"] == deck["id"]),
        )

    def copy_assets():
        copytree(SOURCE / "static", OUTPUT / "static", dirs_exist_ok=True)
        for extension in mobile_nav_assets:
            src = DEMO_MOBILE_NAV / f"nav.{extension}"
            (OUTPUT / f"static/demo-mobile-nav.{extension}").write_bytes(src.read_bytes())
        for key, (_, background, ink, mark) in DEMO_BRANDS.items():
            icon = OUTPUT / "static" / "demo-brands" / f"{key}.svg"
            icon.parent.mkdir(parents=True, exist_ok=True)
            icon.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                f'<rect width="24" height="24" rx="6" fill="{background}"/>'
                f'<g color="{ink}" fill="none" stroke="{ink}" stroke-width="1.6" '
                f'stroke-linecap="round" stroke-linejoin="round">{mark}</g></svg>'
            )
        # Uploaded artwork must survive generating the fallback SVGs unchanged.
        custom = brand_icon("athletics").lstrip("/")
        assert (OUTPUT / custom).read_bytes() == (SOURCE / custom).read_bytes(), custom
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

    def render_notices(deck, output):
        return render(
            "admin_notices",
            output,
            published_url=deck["notices_url"],
            selected_deck=deck,
            published_posts=sorted(
                (
                    post
                    for post in posts
                    if post["deck_id"] == deck["id"] and not deck["is_protected"]
                ),
                key=lambda post: (post["created_at"], post["id"]),
                reverse=True,
            ),
        )

    index = render_deck(general, "")
    pages = [
        index,
        render(
            "demo_gallery",
            "demo",
            gallery_demo=True,
            team_name="NoticeDeck",
            team_logo_url=None,
        ),
        render("notifications", "notifications"),
        render("admin", "demo/admin", renaming_deck=None, deleting_deck=None, error=None),
        render("admin_notice_index", "demo/admin/notices"),
        render("admin_new_deck", "demo/admin/new-deck"),
        render("push", "demo/admin/push"),
        render(
            "site_settings",
            "demo/admin/settings",
            current_site_name=DEMO_BRANDS["campus"][0],
            current_logo_url=brand_icon("campus"),
            error=None,
            saved=False,
        ),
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
                published_url=deck["notices_url"],
            )
        )
        pages.append(render_notices(deck, "demo" + deck["notices_url"]))
    for post in posts:
        deck = decks[post["deck_id"] - 1]
        pages.append(render("post", f"posts/{post['id']}", post=post, deck=deck, active_deck=deck))
        if not deck["is_protected"]:
            pages.append(
                render(
                    "edit_notice",
                    f"demo/admin/decks/{deck['slug']}/posts/{post['id']}/edit",
                    post=post,
                    deck=deck,
                    published_url=deck["notices_url"],
                    error=None,
                )
            )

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

    def render_example(board_path, brand, specs, samples):
        example_decks, example_posts, example_ages = make_fixture(
            specs, samples, board_path=board_path
        )
        default_deck = example_decks[0]
        example_context = {
            "board_path": board_path,
            "sample_ages": example_ages,
            "team_name": DEMO_BRANDS[brand][0],
            "team_logo_url": brand_icon(brand),
            "example_demo": True,
            "decks": example_decks,
            "default_deck": default_deck,
        }
        pages.append(render("notifications", f"{board_path}/notifications", **example_context))
        for deck in example_decks:
            route = board_path if deck["is_default"] else f"{board_path}/decks/{deck['slug']}"
            deck_posts = [post for post in example_posts if post["deck_id"] == deck["id"]]
            page = render(
                "feed",
                route,
                deck=deck,
                active_deck=deck,
                posts=feed_order(deck_posts),
                **example_context,
            )
            pages.append(page)
            for post in deck_posts:
                pages.append(
                    render(
                        "post",
                        f"{board_path}/posts/{post['id']}",
                        post=post,
                        deck=deck,
                        active_deck=deck,
                        **example_context,
                    )
                )
            deck_url = f"{PAGES}{route}/"
            (page.parent / "rss.xml").write_bytes(
                render_rss(
                    deck
                    | {"description": f"Fictional NoticeDeck demo notices. {deck['description']}"},
                    deck_posts,
                    feed_url=f"{deck_url}rss.xml",
                    deck_url=deck_url,
                    item_url=lambda pid: f"{PAGES}{board_path}/posts/{pid}/",
                )
            )

    render_example(
        NEIGHBORHOOD_PATH,
        "neighborhood",
        (("Neighborhood Association", "neighborhood", "Notices from the neighborhood."),),
        NEIGHBORHOOD_SAMPLES,
    )
    render_example(
        ATHLETICS_PATH,
        "athletics",
        (
            ("General", "general", "Schoolwide updates for students and families."),
            ("Football", "football", "Football team announcements."),
            ("Volleyball", "volleyball", "Volleyball team announcements."),
            ("Theater", "theater", "Rehearsals, auditions, and school performances."),
        ),
        ATHLETICS_SAMPLES,
    )

    render_example(
        VOLUNTEERS_PATH,
        "volunteers",
        (
            ("General", "general", "Community events and volunteer reminders."),
            ("Shift Updates", "shifts", "Schedule changes and open volunteer shifts."),
        ),
        VOLUNTEERS_SAMPLES,
    )

    render_example(RADIO_PATH, "radio", RADIO_DECKS, RADIO_SAMPLES)

    render_example(TOWN_PATH, "town", TOWN_DECKS, TOWN_SAMPLES)

    copy_assets()
    (OUTPUT / "static/demo-footer.css").write_bytes(DEMO_FOOTER_CSS.read_bytes())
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
        "<title>Game Club · NoticeDeck</title>"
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
    sample_admin = (OUTPUT / "demo/admin/index.html").read_text()
    assert 'href="../../demo/admin/notices/"' in sample_admin
    assert "Edit or delete" not in sample_admin and 'id="published"' not in sample_admin
    assert 'aria-label="Deck directory"' in sample_admin and "/admin/new-deck/" in sample_admin
    assert 'id="deck-name"' not in sample_admin
    add_deck = (OUTPUT / "demo/admin/new-deck/index.html").read_text()
    assert "You can’t create a deck here." in add_deck
    sample_notices = (OUTPUT / "demo/admin/notices/index.html").read_text()
    assert re.search(
        r'aria-current="page">\s*<svg.+?</svg>\s*<span>Notices</span>', sample_notices, re.DOTALL
    )
    assert 'class="page-shell admin-shell' in sample_notices
    assert re.search(r'/admin-shell\.css\?v=[a-f0-9]{16}"', sample_notices)
    assert re.search(r'/site\.css\?v=[a-f0-9]{16}"', index.read_text())
    assert 'class="page-shell admin-shell' not in index.read_text()
    assert 'aria-label="Notice categories"' in sample_notices
    assert "/admin/notices/general/" in sample_notices and 'id="published"' not in sample_notices
    sample_category = (OUTPUT / "demo/admin/notices/general/index.html").read_text()
    assert "Edit or delete" in sample_category and 'id="published"' in sample_category
    assert "All notice categories" in sample_category and "New notice" in sample_category
    sample_composer = (OUTPUT / "demo/admin/decks/general/index.html").read_text()
    assert 'id="published"' not in sample_composer
    book_club = (OUTPUT / "decks/book-club/index.html").read_text()
    book_ages = re.findall(r'data-preview-age="([0-9]+)"', book_club)
    assert len(book_ages) == len(set(book_ages)) == 7
    assert all(0 < int(age) < 6 * 86400 for age in book_ages)
    assert "Book Club moved to the library" in book_club
    assert "Friday game night" not in book_club
    locked = OUTPUT / "decks/club-officers/index.html"
    assert "Protected deck" in locked.read_text()
    assert "application/rss+xml" not in locked.read_text()
    assert "For demonstration only." in locked.read_text()
    assert not (locked.parent / "rss.xml").exists()
    assert "For demonstration only." in index.read_text()
    assert 'type="button" disabled>Save notifications</button>' in index.read_text()
    assert 'data-push-preferences' not in index.read_text()
    assert 'push.js' not in index.read_text()
    neighborhood_html = (OUTPUT / NEIGHBORHOOD_PATH / "index.html").read_text()
    assert "Saturday cleanup starts at 10" in neighborhood_html
    assert "Club fair" not in neighborhood_html and "Game Club" not in neighborhood_html
    assert 'href="../../examples/neighborhood/posts/1/"' in neighborhood_html
    assert 'href="../../examples/neighborhood/rss.xml"' in neighborhood_html
    gallery = (OUTPUT / "demo/index.html").read_text()
    assert all(
        f'href="{link}"' in gallery
        for link in (
            "../",
            "../examples/neighborhood/",
            "../examples/athletics/",
            "../examples/volunteers/",
            "../examples/radio-club/",
            "../examples/small-town/",
        )
    )
    football = (OUTPUT / ATHLETICS_PATH / "decks/football/index.html").read_text()
    volleyball = (OUTPUT / ATHLETICS_PATH / "decks/volleyball/index.html").read_text()
    school_closure = "No school today due to icy roads"
    school_details = "Buses won’t run, and after-school activities are canceled."
    general = (OUTPUT / ATHLETICS_PATH / "index.html").read_text()
    closure_post = (OUTPUT / ATHLETICS_PATH / "posts/3/index.html").read_text()
    assert school_closure in general and school_closure in closure_post
    assert school_details in closure_post
    assert school_closure in general.split("</article>", 1)[0]
    assert general.count("notice-pinned") == 1
    assert "Saturday games use the east entrance" in general
    assert "Team bus leaves at 4:15 on Thursday" in football and school_closure not in football
    assert (
        "Volleyball practice moves indoors today" in volleyball
        and school_closure not in volleyball
    )
    for route, brand in (
        ("", "campus"),
        (NEIGHBORHOOD_PATH, "neighborhood"),
        (ATHLETICS_PATH, "athletics"),
        (VOLUNTEERS_PATH, "volunteers"),
        (RADIO_PATH, "radio"),
        (TOWN_PATH, "town"),
    ):
        sample = (OUTPUT / route / "index.html").read_text()
        assert f">{DEMO_BRANDS[brand][0]}</span>" in sample, (route, brand)
        assert sample.count(brand_icon(brand).lstrip("/")) == 2, (route, brand)
        source_id, target_id, link_label = DEMO_NOTICE_LINKS[route]
        source = (OUTPUT / route / f"posts/{source_id}/index.html").read_text()
        target_suffix = f"{route + '/' if route else ''}posts/{target_id}/"
        for page in (sample, source):
            links = re.findall(
                r'class="notice-body notice-link"><a href="([^"]+)" rel="noreferrer">([^<]+)</a>',
                page,
            )
            assert len(links) == 1, (route, links)
            href, label = links[0]
            assert href.endswith(target_suffix) and label == link_label, (route, links)
    assert all(
        sum(sample[1] == slug for sample in ATHLETICS_SAMPLES) == count
        for slug, count in (("general", 6), ("football", 4), ("volleyball", 5), ("theater", 6))
    )
    assert all(0 < sample[-1] < 7 * 86400 for sample in ATHLETICS_SAMPLES)
    theater = (OUTPUT / ATHLETICS_PATH / "decks/theater/index.html").read_text()
    assert "rehearsal moved to the black box" in theater and school_closure not in theater
    for route, label in (
        ("", "Saturday antenna workshop"),
        ("decks/nets", "check-in net starts at 8"),
        ("decks/repeater-status", "Hilltop repeater is back on the air"),
    ):
        radio_page = (OUTPUT / RADIO_PATH / route / "index.html").read_text()
        assert label in radio_page and radio_page.count("data-preview-age=") == 3
    town_root = OUTPUT / TOWN_PATH
    library = (town_root / "index.html").read_text()
    council = (town_root / "decks/town-council/index.html").read_text()
    assert library.count("data-preview-age=") == council.count("data-preview-age=") == 5
    assert "Library opens at noon Thursday" in library and "Budget workshop" not in library
    assert "Budget workshop" in council and "Library opens at noon Thursday" not in council
    events = (town_root / "decks/town-events/index.html").read_text()
    assert events.count("data-preview-age=") == 5
    assert "farmers market moves to the fire hall" in events and "Budget workshop" not in events
    shifts = (OUTPUT / VOLUNTEERS_PATH / "decks/shifts/index.html").read_text()
    assert "Saturday sorting shift moved to noon" in shifts and "Food drive starts" not in shifts
    print(f"Validated {len(pages)} static preview pages.")


if __name__ == "__main__":
    main()
