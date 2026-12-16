"""Actions that post nothing: an action may declare that it posts nothing in the books (`Action.posts=False`), such as
one that hands a file to another system. Such an action is never compared, and a rule with it reaches automatic from
shadow without the hit-rate gate, which it could never pass; every other condition of a change of mode holds as for
any rule. An action posts unless it says otherwise; of the app's packs only the actions of the delivery pack, which send
a file over HTTP or by mail, say otherwise. The other actions here are registered only in these tests."""

from unittest import TestCase

from automatisierungsbote.core.lifecycle import (
	MANAGER,
	REVIEWER,
	Mode,
	RuleState,
	TransitionRefused,
	mode_transition,
)
from automatisierungsbote.core.registry import Action, InvalidEntry, Kind, build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.tests.test_evaluation import build as build_preview
from automatisierungsbote.tests.test_evaluation import execute, undo

DELIVERY = "todo.delivery"


class PostsNothingActionTest(TestCase):
	def test_an_action_posts_unless_it_says_otherwise(self):
		self.assertTrue(Action("todo.create", build_preview, execute, undo).posts)
		self.assertFalse(Action(DELIVERY, build_preview, execute, undo, compared=False, posts=False).posts)

	def test_a_posts_that_is_not_true_or_false_is_refused(self):
		for value in (0, "no", None):
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Action(DELIVERY, build_preview, execute, undo, compared=False, posts=value)

	def test_an_action_that_posts_nothing_is_not_compared(self):
		with self.assertRaises(InvalidEntry):
			Action(DELIVERY, build_preview, execute, undo, posts=False)

	def test_the_actions_of_the_packs_of_the_app_that_post_nothing_send_a_file(self):
		registry = build(PACKS)
		actions = registry.entries(Kind.ACTION)
		self.assertTrue(actions)
		self.assertEqual(
			[entry.name for entry in actions if not entry.declaration.posts],
			["delivery.send_file", "delivery.send_mail"],
		)
		for name in ("delivery.send_file", "delivery.send_mail"):
			self.assertFalse(registry.action(name).compared)


class PostsNothingModeTest(TestCase):
	def test_a_rule_that_posts_nothing_becomes_automatic_from_shadow_without_the_gate(self):
		for state in (RuleState.RELEASED, RuleState.SUSPENDED):
			with self.subTest(state=state):
				change = mode_transition(
					state, Mode.SHADOW, Mode.AUTOMATIC, role=MANAGER, reason="it posts nothing", posts=False
				)
				self.assertEqual((change.source, change.target), (Mode.SHADOW, Mode.AUTOMATIC))

	def test_only_false_lifts_the_gate(self):
		for value in (True, 0, None, "no"):
			with self.subTest(posts=value), self.assertRaises(TransitionRefused) as refused:
				mode_transition(
					RuleState.RELEASED, Mode.SHADOW, Mode.AUTOMATIC, role=MANAGER, reason="x", posts=value
				)
			self.assertEqual(refused.exception.code, "gate_not_passed")

	def test_everything_else_holds_for_a_rule_that_posts_nothing(self):
		cases = (
			({"state": RuleState.DRAFT}, "gate_not_passed"),
			({"source": Mode.OFF}, "mode_change_not_allowed"),
			({"source": Mode.PROPOSAL}, "mode_change_not_allowed"),
			({"role": REVIEWER}, "role_not_allowed"),
			({"reason": " "}, "reason_missing"),
			({"fallback": True}, "fallback_not_automatic"),
			({"state": RuleState.RETIRED}, "state_not_allowed"),
		)
		for changes, code in cases:
			arguments = {
				"state": RuleState.RELEASED,
				"source": Mode.SHADOW,
				"role": MANAGER,
				"reason": "it posts nothing",
				**changes,
			}
			with self.subTest(changes=changes), self.assertRaises(TransitionRefused) as refused:
				mode_transition(
					arguments.pop("state"), arguments.pop("source"), Mode.AUTOMATIC, posts=False, **arguments
				)
			self.assertEqual(refused.exception.code, code)
