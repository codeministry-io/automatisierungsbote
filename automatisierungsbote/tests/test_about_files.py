"""Über Automatisierungsbote, read from the files without a bench: the block at the bottom of the workspace that
says who makes the app, which version is installed and where its source, documentation, issues and community chat
are."""

import csv
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import __version__, hooks
from automatisierungsbote.about import (
	BLOCK,
	DISCLAIMER,
	LICENCE,
	TEXTS,
	TITLE,
	documentation_language,
	links,
	render,
)

APP = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = APP.parent
WORKSPACE = APP / "automatisierungsbote" / "workspace" / "automatisierungsbote" / "automatisierungsbote.json"
ENDPOINT = APP / "about_block.py"
FIXTURE = APP / "fixtures" / "custom_html_block.json"
TRANSLATIONS = APP / "translations" / "de.csv"
METHOD = "automatisierungsbote.about_block.render"
REPOSITORY = "https://github.com/encircle360-oss/automatisierungsbote"
SERVICES = ("encircle360.com", "https://encircle360.com/?ref=automatisierungsbote")
COMMUNITY = ("Community (Matrix)", "https://matrix.to/#/#oss:encircle360.com")
# What the block shows in German, word for word, and where its links lead.
GERMAN = {
	"title": f"Automatisierungsbote {__version__}",
	"licence": "Automatisierungsbote ist freie Software (AGPL-3.0) der encircle360 GmbH und aller Mitwirkenden.",
	"disclaimer": "Ohne Gewähr. Wer sie betreibt, bleibt für jede Buchung verantwortlich, die sie vorschlägt oder vornimmt.",
	"services": "Einführung, Betrieb und Unterstützung: encircle360.com",
}
GERMAN_LINKS = [
	("Quelltext", REPOSITORY),
	("Dokumentation", f"{REPOSITORY}/blob/main/docs/de/index.md"),
	("Fehler melden", f"{REPOSITORY}/issues"),
	COMMUNITY,
	("Haftungsausschluss", f"{REPOSITORY}/blob/main/README.de.md#haftungsausschluss"),
	SERVICES,
]
ENGLISH_LINKS = [
	("Source Code", REPOSITORY),
	("Documentation", f"{REPOSITORY}/blob/main/docs/en/index.md"),
	("Report a Problem", f"{REPOSITORY}/issues"),
	COMMUNITY,
	("Disclaimer", f"{REPOSITORY}/blob/main/README.md#disclaimer"),
	SERVICES,
]


def translations() -> dict[str, str]:
	"""The rows without a context; a row with one translates the label of a field of a DocType."""
	with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
		return {row[0]: row[1] for row in csv.reader(file) if len(row) == 2}


def german(text: str) -> str:
	return translations().get(text, text)


def anchors(markdown: str) -> set[str]:
	"""The anchors GitHub gives the headings of a Markdown page."""
	found = set()
	for line in markdown.splitlines():
		if match := re.match(r"#{1,6} (.+)", line):
			found.add(re.sub(r"[^\w\- ]", "", match[1].strip().lower()).replace(" ", "-"))
	return found


class Markup(HTMLParser):
	"""The elements of a piece of HTML with their attributes, the links with their text, and the text."""

	def __init__(self, markup: str):
		super().__init__()
		self.elements: list[tuple[str, dict[str, str | None]]] = []
		self.links: list[tuple[str, dict[str, str | None]]] = []
		self.text: list[str] = []
		self._link: dict[str, str | None] | None = None
		self._link_text: list[str] = []
		self.feed(markup)

	def handle_starttag(self, tag, attrs):
		self.elements.append((tag, dict(attrs)))
		if tag == "a":
			self._link, self._link_text = dict(attrs), []

	def handle_endtag(self, tag):
		if tag == "a" and self._link is not None:
			self.links.append(("".join(self._link_text).strip(), self._link))
			self._link = None

	def handle_data(self, data):
		self.text.append(data)
		if self._link is not None:
			self._link_text.append(data)

	def lines(self) -> str:
		return " ".join(line for line in (re.sub(r"\s+", " ", part).strip() for part in self.text) if line)


def remote(markup: str) -> list[str]:
	"""Whatever in a piece of HTML would make the browser load something by itself rather than on a click."""
	found = re.findall(r"<\s*(?:script|link|iframe|object|embed|video|audio|source)\b", markup, re.IGNORECASE)
	found += re.findall(r"url\(|@import|srcset", markup, re.IGNORECASE)
	parsed = Markup(markup)
	found += [
		value or ""
		for _tag, attributes in parsed.elements
		for name, value in attributes.items()
		if name in {"src", "poster", "data"} and not (value or "").startswith("/assets/automatisierungsbote/")
	]
	found += [
		attributes.get("href") or ""
		for tag, attributes in parsed.elements
		if tag != "a" and "href" in attributes
	]
	return found


class AboutBlockTest(TestCase):
	def setUp(self):
		self.markup = render(german, language="de")
		self.parsed = Markup(self.markup)

	def test_shows_the_logo_the_version_the_licence_and_the_links_in_german(self):
		self.assertIn(
			("img", "/assets/automatisierungsbote/images/automatisierungsbote-logo.svg"),
			[(tag, attributes.get("src")) for tag, attributes in self.parsed.elements],
		)
		self.assertTrue((APP / "public" / "images" / "automatisierungsbote-logo.svg").is_file())
		lines = self.parsed.lines()
		for part, text in GERMAN.items():
			with self.subTest(part=part):
				self.assertIn(text, lines)
		self.assertEqual([(text, attributes["href"]) for text, attributes in self.parsed.links], GERMAN_LINKS)

	def test_links_the_english_pages_in_english_and_in_any_other_language(self):
		for language in ("en", "fr", "es-MX"):
			with self.subTest(language=language):
				parsed = Markup(render(str, language=language))
				self.assertEqual(
					[(text, attributes["href"]) for text, attributes in parsed.links], ENGLISH_LINKS
				)
		self.assertEqual(Markup(render(str)).links, Markup(render(str, language="en")).links)

	def test_a_regional_german_gets_the_german_pages(self):
		for language in ("de", "de-AT", "DE-ch"):
			with self.subTest(language=language):
				self.assertEqual(documentation_language(language), "de")

	def test_shows_the_version_it_is_given_and_by_default_the_installed_one(self):
		self.assertIn(f"Automatisierungsbote {__version__}", Markup(render(str)).lines())
		self.assertIn("Automatisierungsbote 99.1.0", Markup(render(str, "99.1.0")).lines())
		self.assertIn("Automatisierungsbote 1&lt;2", render(str, "1<2"))

	def test_names_the_publisher(self):
		self.assertIn("encircle360 GmbH", LICENCE)
		self.assertIn("No warranty", DISCLAIMER)

	def test_the_pages_it_links_in_the_repository_exist(self):
		for language in ("en", "de"):
			for text, url in links(language):
				path = url.removeprefix(f"{REPOSITORY}/").split("/", 2)
				if path[0] in {"blob", "tree"}:
					file, _, anchor = path[2].partition("#")
					with self.subTest(link=text, language=language):
						page = REPOSITORY_ROOT / file
						self.assertTrue(page.is_file())
						if anchor:
							self.assertIn(anchor, anchors(page.read_text(encoding="utf-8")))

	def test_every_link_opens_in_a_new_tab_without_telling_where_it_came_from(self):
		for text, attributes in self.parsed.links:
			with self.subTest(link=text):
				self.assertEqual(attributes.get("target"), "_blank")
				self.assertEqual(set((attributes.get("rel") or "").split()), {"noopener", "noreferrer"})

	def test_loads_nothing_from_another_site(self):
		self.assertEqual(remote(self.markup), [])

	def test_follows_the_colours_of_the_desk_in_light_and_dark(self):
		self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|\b(?:white|black)\b", self.markup), [])
		for variable in ("--border-color", "--card-bg", "--text-color"):
			with self.subTest(variable=variable):
				self.assertIn(f"var({variable}", self.markup)

	def test_wraps_on_a_narrow_screen(self):
		(section,) = [attributes for tag, attributes in self.parsed.elements if tag == "section"]
		self.assertIn("flex-wrap: wrap", section["style"] or "")
		self.assertIn("min-width: 0", self.markup)

	def test_escapes_what_a_translation_brings(self):
		self.assertNotIn("<b>", render(lambda text: f"<b>{text}</b>"))

	def test_every_text_reads_in_german(self):
		self.assertEqual(sorted(set(TEXTS) - translations().keys()), [])
		self.assertEqual(german(TITLE), BLOCK)


class AboutBlockPlacesTest(TestCase):
	def test_the_workspace_ends_with_the_block(self):
		workspace = json.loads(WORKSPACE.read_text(encoding="utf-8"))
		blocks = json.loads(workspace["content"])
		self.assertEqual(
			(blocks[-1]["type"], blocks[-1]["data"]),
			("custom_block", {"custom_block_name": BLOCK, "col": 12}),
		)
		self.assertEqual(workspace["custom_blocks"], [{"custom_block_name": BLOCK, "label": BLOCK}])

	def test_the_block_is_a_fixture_open_to_every_user_of_the_desk(self):
		self.assertIn({"dt": "Custom HTML Block", "filters": [["name", "=", BLOCK]]}, hooks.fixtures)
		self.assertEqual(sorted(path.name for path in FIXTURE.parent.iterdir()), [FIXTURE.name])
		(block,) = json.loads(FIXTURE.read_text(encoding="utf-8"))
		self.assertEqual(
			{key: block[key] for key in ("doctype", "name", "private", "roles")},
			{"doctype": "Custom HTML Block", "name": BLOCK, "private": 0, "roles": []},
		)
		self.assertEqual(remote(block["html"]), [])
		self.assertIn(f'method: "{METHOD}"', block["script"])
		self.assertIn("root_element.querySelector", block["script"])
		self.assertNotIn("http", block["script"] + (block["style"] or ""))

	def test_the_desk_gets_the_block_from_the_endpoint_in_the_language_of_the_user(self):
		source = ENDPOINT.read_text(encoding="utf-8")
		self.assertRegex(source, r"@frappe\.whitelist\(\)\ndef render\(\) -> str:")
		self.assertIn('return about.render(_, language=frappe.local.lang or "en")', source)

	def test_removing_the_app_removes_the_block(self):
		self.assertEqual(hooks.after_uninstall, ["automatisierungsbote.install.after_uninstall"])
