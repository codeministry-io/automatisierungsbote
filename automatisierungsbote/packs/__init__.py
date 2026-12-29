"""The packs of the app. Each pack registers its fact providers, actions and checks into the core's registry."""

from automatisierungsbote.packs import accounting, documents, receivables

PACKS = (accounting, documents, receivables)
