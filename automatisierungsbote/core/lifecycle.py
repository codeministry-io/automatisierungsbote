"""The states and modes of a rule, the changes between them, and who may make each change.

The state says whether a rule version takes part at all; the mode says how far it may go. Both tables are data:
`STATE_TRANSITIONS` and `MODE_TRANSITIONS`. The roles are names here and are checked against the person elsewhere;
these functions only say whether a change is allowed for a role, and refuse with a reason code otherwise.

- A draft has no effect. Releasing it makes it count; a released version can be suspended and resumed, and it is
  retired when it is amended or no longer needed. A retired version stays as it was and never comes back.
- A mode can be changed on a draft, a released or a suspended version, never on a retired one. Every mode change
  needs a reason. A version reaches `automatic` only from `shadow` and only when the hit-rate gate (`gate.py`) has
  passed for it; a draft never starts in `automatic`.
- A version whose action is a fallback (`registry.Action.fallback`) is never `automatic`, neither when it is
  released nor by a change of mode (`mode_allowed`).
- A version whose action posts nothing (`registry.Action.posts`) reaches `automatic` from `shadow` without the
  gate: its shadow decisions are never compared, so the gate could never pass for it. Everything else holds."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

MANAGER = "Automatisierungsbote Manager"
"""The role that releases, suspends, resumes and retires rules and changes their modes, keeps the settings, and does
everything the reviewer does."""
REVIEWER = "Automatisierungsbote Reviewer"
"""The role that works through the decisions: confirms, changes and rejects proposals, undoes executed decisions,
has documents evaluated again and saves drafts of rules from decisions, which only a manager releases."""
REVIEWING = (REVIEWER, MANAGER)
"""The roles that handle decisions, in the order a refusal names them."""
ENGINE = "Automatisierungsbote"
"""The role of the acting user of the engine; it may only suspend a rule, after an undo that names the rule wrong."""


def may_review(roles: Iterable[str]) -> bool:
	"""Whether a person with these roles handles decisions: the reviewer or the manager."""
	return not set(REVIEWING).isdisjoint(roles)


def may_manage(roles: Iterable[str]) -> bool:
	"""Whether a person with these roles manages rules and settings: the manager only."""
	return MANAGER in set(roles)


class RuleState(StrEnum):
	DRAFT = "draft"
	RELEASED = "released"
	SUSPENDED = "suspended"
	RETIRED = "retired"


class Mode(StrEnum):
	"""How far a released rule may go, from least to most: nothing, record only, propose, act without a person."""

	OFF = "off"
	SHADOW = "shadow"
	PROPOSAL = "proposal"
	AUTOMATIC = "automatic"

	@property
	def rank(self) -> int:
		return list(Mode).index(self)


class TransitionRefused(Exception):
	"""A change of state or mode that is not allowed; `code` is a plain name for logs."""

	def __init__(self, code: str, message: str) -> None:
		super().__init__(message)
		self.code = code


@dataclass(frozen=True)
class StateTransition:
	name: str
	source: RuleState
	target: RuleState
	roles: frozenset[str]
	needs_reason: bool


STATE_TRANSITIONS: tuple[StateTransition, ...] = (
	StateTransition("release", RuleState.DRAFT, RuleState.RELEASED, frozenset({MANAGER}), needs_reason=False),
	StateTransition("discard", RuleState.DRAFT, RuleState.RETIRED, frozenset({MANAGER}), needs_reason=False),
	StateTransition(
		"suspend", RuleState.RELEASED, RuleState.SUSPENDED, frozenset({MANAGER, ENGINE}), needs_reason=True
	),
	StateTransition(
		"resume", RuleState.SUSPENDED, RuleState.RELEASED, frozenset({MANAGER}), needs_reason=True
	),
	StateTransition("retire", RuleState.RELEASED, RuleState.RETIRED, frozenset({MANAGER}), needs_reason=True),
	StateTransition(
		"retire", RuleState.SUSPENDED, RuleState.RETIRED, frozenset({MANAGER}), needs_reason=True
	),
)


@dataclass(frozen=True)
class ModeTransition:
	source: Mode
	target: Mode
	roles: frozenset[str]
	needs_gate: bool


MODE_STATES = frozenset({RuleState.DRAFT, RuleState.RELEASED, RuleState.SUSPENDED})
"""The states in which a mode may be changed."""

MODE_TRANSITIONS: tuple[ModeTransition, ...] = tuple(
	ModeTransition(source, target, frozenset({MANAGER}), needs_gate=target == Mode.AUTOMATIC)
	for source in Mode
	for target in Mode
	if source != target and (target != Mode.AUTOMATIC or source == Mode.SHADOW)
)
"""Every mode change that is allowed: any change but into `automatic`, which only `shadow` reaches."""


def _reason_given(reason: object) -> bool:
	return isinstance(reason, str) and bool(reason.strip())


def state_transition(source: RuleState, target: RuleState, *, role: str, reason: str = "") -> StateTransition:
	"""The transition from one state to another for a role; raises `TransitionRefused` when there is none, when the
	role may not make it, or when it needs a reason and none is given."""
	source, target = RuleState(source), RuleState(target)
	found = next(
		(item for item in STATE_TRANSITIONS if item.source == source and item.target == target), None
	)
	if found is None:
		raise TransitionRefused("state_change_not_allowed", f"a {source} rule cannot become {target}")
	if role not in found.roles:
		raise TransitionRefused("role_not_allowed", f"the role {role!r} may not {found.name} a rule")
	if found.needs_reason and not _reason_given(reason):
		raise TransitionRefused("reason_missing", f"to {found.name} a rule needs a reason")
	return found


def mode_allowed(mode: Mode, *, fallback: bool) -> None:
	"""Whether a rule may be in a mode at all; raises `TransitionRefused` for `automatic` on a fallback action, which
	is at best a proposal."""
	if Mode(mode) == Mode.AUTOMATIC and fallback is not False:
		raise TransitionRefused(
			"fallback_not_automatic", "a rule whose action is a fallback is never automatic"
		)


def mode_transition(
	state: RuleState,
	source: Mode,
	target: Mode,
	*,
	role: str,
	reason: str,
	gate_passed: bool = False,
	fallback: bool = False,
	posts: bool = True,
) -> ModeTransition:
	"""The change of a rule's mode for a role; raises `TransitionRefused` when the state does not allow a mode
	change, when the change is not in the table, when the role may not make it, when no reason is given, when the
	target is `automatic` and the rule's action is a fallback, or when it needs the hit-rate gate and the gate has
	not passed. The gate is not needed when the rule's action posts nothing (`posts` is False and nothing else).
	A draft never becomes `automatic`."""
	state, source, target = RuleState(state), Mode(source), Mode(target)
	if state not in MODE_STATES:
		raise TransitionRefused("state_not_allowed", f"the mode of a {state} rule cannot change")
	found = next((item for item in MODE_TRANSITIONS if item.source == source and item.target == target), None)
	if found is None:
		raise TransitionRefused("mode_change_not_allowed", f"a rule in {source} cannot change to {target}")
	if role not in found.roles:
		raise TransitionRefused("role_not_allowed", f"the role {role!r} may not change the mode of a rule")
	if not _reason_given(reason):
		raise TransitionRefused("reason_missing", "a change of mode needs a reason")
	mode_allowed(target, fallback=fallback)
	if found.needs_gate and (state == RuleState.DRAFT or (gate_passed is not True and posts is not False)):
		raise TransitionRefused(
			"gate_not_passed", "a rule becomes automatic only after its shadow decisions pass"
		)
	return found
