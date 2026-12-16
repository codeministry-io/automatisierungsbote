"""Makes the folder of the outgoing documents on a site that had the app before it existed."""

from automatisierungsbote.packs.delivery import delivery_site


def execute():
	delivery_site.ensure_folder()
