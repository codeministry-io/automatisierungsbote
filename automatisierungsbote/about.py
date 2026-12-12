"""Über Automatisierungsbote: who makes the app, which version is installed and where its source, documentation,
issues, community chat and disclaimer are, the block at the bottom of the workspace (about_block.py serves it to
the desk). The block loads nothing from another site; its links open in a new tab and tell their target nothing of
the site."""

from collections.abc import Callable
from html import escape

from automatisierungsbote import __version__

# The Custom HTML Block of the workspace, automatisierungsbote/fixtures/custom_html_block.json. The desk finds a
# block of a workspace by its translated label, so the name reads the same in every language.
BLOCK = "Über Automatisierungsbote"
REPOSITORY = "https://github.com/encircle360-oss/automatisierungsbote"
LOGO = "/assets/automatisierungsbote/images/automatisierungsbote-logo.svg"
SERVICES = "https://encircle360.com/?ref=automatisierungsbote"
COMMUNITY = "https://matrix.to/#/#oss:encircle360.com"
# The languages of the documentation; any other language of the desk gets the English pages.
LANGUAGES = ("en", "de")
README = {"en": "README.md#disclaimer", "de": "README.de.md#haftungsausschluss"}
TITLE = "About Automatisierungsbote"
LICENCE = "Automatisierungsbote is free software (AGPL-3.0) by encircle360 GmbH and all contributors."
DISCLAIMER = "No warranty. Whoever runs it stays responsible for every entry it proposes or makes."
SERVICES_TEXT = "Introduction, Operation and Support: {0}"
LABELS = ("Source Code", "Documentation", "Report a Problem", "Community (Matrix)", "Disclaimer")
TEXTS = (TITLE, LICENCE, DISCLAIMER, SERVICES_TEXT, *LABELS)


def documentation_language(language: str) -> str:
	"""The language of the documentation for a language of the desk such as "de" or "de-AT"."""
	base = language.split("-")[0].lower()
	return base if base in LANGUAGES else "en"


def links(language: str = "en") -> tuple[tuple[str, str], ...]:
	docs = documentation_language(language)
	return tuple(
		zip(
			LABELS,
			(
				REPOSITORY,
				f"{REPOSITORY}/blob/main/docs/{docs}/index.md",
				f"{REPOSITORY}/issues",
				COMMUNITY,
				f"{REPOSITORY}/blob/main/{README[docs]}",
			),
			strict=True,
		)
	)


def _link(text: str, url: str) -> str:
	return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{escape(text)}</a>'


def render(translate: Callable[[str], str], version: str = __version__, language: str = "en") -> str:
	"""The block in the language of translate, with the colours of the desk and wrapping on a narrow screen."""
	items = "".join(
		f'<li class="list-inline-item">{_link(translate(label), url)}</li>' for label, url in links(language)
	)
	services = escape(translate(SERVICES_TEXT)).replace("{0}", _link("encircle360.com", SERVICES))
	return (
		f'<section class="automatisierungsbote-about" aria-label="{escape(translate(TITLE))}" style="display: flex; '
		"flex-wrap: wrap; align-items: flex-start; gap: var(--padding-md, 1rem); padding: var(--padding-md, 1rem); "
		"border: 1px solid var(--border-color); border-radius: var(--border-radius-md, 0.5rem); "
		'background: var(--card-bg); color: var(--text-color);">'
		f'<img src="{LOGO}" alt="" width="40" height="40" style="flex: none;">'
		'<div style="flex: 1 1 16rem; min-width: 0;">'
		f'<div style="font-weight: 600;">Automatisierungsbote {escape(version)}</div>'
		f'<p class="text-muted" style="margin: 0.25rem 0 0;">{escape(translate(LICENCE))}</p>'
		f'<p class="text-muted" style="margin: 0 0 0.25rem;">{escape(translate(DISCLAIMER))}</p>'
		f'<ul class="list-inline" style="margin: 0 0 0.25rem;">{items}</ul>'
		f'<p class="text-muted" style="margin: 0;">{services}</p>'
		"</div></section>"
	)
