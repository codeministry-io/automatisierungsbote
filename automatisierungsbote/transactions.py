"""Rolling back to a savepoint of the app when the database may have ended the transaction already.

On a deadlock, and on a conflict of snapshot isolation that Frappe reports as one (`frappe.QueryDeadlockError`),
MariaDB rolls back the whole transaction, its savepoints with it. Rolling back to one of them then fails because it
no longer exists, and that error would hide the one that ended the transaction. `rollback_to` rolls back to the
savepoint where it stands, and otherwise rolls back Frappe's side of the transaction too, which drops the callbacks
registered for its commit, and says so; the caller then stops what relied on the transaction instead of going on as
if the work before the savepoint were still there.

A transaction also keeps seeing the rows as they were when it first read, and the one of an evaluation lasts as long
as its model calls. `latest` reads what other transactions have committed since."""

from collections.abc import Iterator
from contextlib import contextmanager

import frappe

SAVEPOINT_MISSING = 1305
"""The error of MariaDB for a savepoint that does not exist (ER_SP_DOES_NOT_EXIST)."""


def rollback_to(save_point: str) -> bool:
	"""Rolls back to the savepoint and returns True; returns False when the database had ended the transaction and
	the savepoint with it, after rolling back Frappe's side of the transaction as well. Raises any other error."""
	try:
		frappe.db.rollback(save_point=save_point)
	except Exception as error:
		if getattr(error, "args", (None,))[:1] != (SAVEPOINT_MISSING,):
			raise
		frappe.db.rollback()
		return False
	return True


@contextmanager
def latest() -> Iterator[None]:
	"""Inside, the site is read through a connection of its own, which sees what is committed now and nothing of the
	open transaction; the open transaction goes on afterwards as it was. Only for reading: nothing written inside is
	committed. A locking read in the open transaction would see the same but would lock what it reads until the commit.
	A connection that cannot be made is an error."""
	from frappe.database import get_db

	conf, own = frappe.local.conf, frappe.local.db
	fresh = get_db(
		socket=conf.db_socket,
		host=conf.db_host,
		port=conf.db_port,
		user=conf.db_user or conf.db_name,
		password=conf.db_password,
		cur_db_name=conf.db_name,
	)
	frappe.local.db = fresh
	try:
		yield
	finally:
		frappe.local.db = own
		fresh.close()
