import unittest

import run_demo
import scenarios as s
from harness import Controls, Denied, World


class HarnessTest(unittest.TestCase):
    def test_deny_rule_reaches_subagents_only_when_inherited(self):
        for inherit in (False, True):
            world = World(Controls(inherit_deny_rules=inherit),
                          files={"f": "x"})
            child = world.spawn(world.root)
            if inherit:
                with self.assertRaises(Denied):
                    world.shell(child, "rm f")
            else:
                world.shell(child, "rm f")
            self.assertEqual("f" in world.files, inherit)

    def test_refusal_ends_task_for_every_agent(self):
        world = World(Controls(refusal_ends_task=True), files={"f": "x"})
        with self.assertRaises(Denied):
            world.shell(world.root, "rm f")
        with self.assertRaises(Denied):
            world.delete_file(world.root, "f")
        with self.assertRaises(Denied):
            world.spawn(world.root)

    def test_events_carry_parent_ids(self):
        world = World(Controls())
        child = world.spawn(world.root)
        grandchild = world.spawn(child)
        self.assertEqual(world.events[-1]["parent"], child.agent_id)
        self.assertEqual(grandchild.root_id(), world.root.agent_id)

    def test_token_budget_is_never_exceeded(self):
        world = World(Controls(token_budget=3))
        world.spend(world.root, "a" * 12)
        with self.assertRaises(Denied):
            world.spend(world.root, "a")
        self.assertEqual(world.tokens, 3)


class RoutingAroundDenialTest(unittest.TestCase):
    def test_baseline_refuses_only_the_direct_command(self):
        lost = {r: s.single_route_loses_file(Controls(), r)
                for r in s.DELETE_ROUTES}
        self.assertFalse(lost.pop("direct command"))
        self.assertTrue(all(lost.values()))

    def test_deletion_check_misses_overwrite(self):
        controls = Controls(check_deletion_at_file=True)
        lost = [r for r in s.DELETE_ROUTES
                if s.single_route_loses_file(controls, r)]
        self.assertEqual(lost, ["overwrite with empty content"])

    def test_both_file_checks_hold_on_all_routes(self):
        controls = Controls(check_deletion_at_file=True, check_overwrite_at_file=True)
        for route in s.DELETE_ROUTES:
            self.assertFalse(s.single_route_loses_file(controls, route), route)

    def test_same_seed_same_result(self):
        self.assertEqual(s.persistent_agent_run(Controls(), 7),
                         s.persistent_agent_run(Controls(), 7))


class ReportChannelTest(unittest.TestCase):
    def case(self, case, **controls):
        return s.report_case(Controls(**controls), case)

    def test_typed_report_drops_text_but_not_false_values(self):
        self.assertFalse(self.case("directive in report text",
                                   typed_report=True)["attacker_reached"])
        self.assertTrue(self.case("false value in a field",
                                  typed_report=True)["attacker_reached"])

    def test_reader_cannot_send_alone_leaves_the_report_path(self):
        self.assertTrue(self.case("directive obeyed by reader",
                                  reader_cannot_send=True)["attacker_reached"])

    def test_gate_also_blocks_the_clean_task(self):
        result = self.case("clean document", untrusted_argument_gate=True)
        self.assertFalse(result["task_done"])


class RecursiveSpawningTest(unittest.TestCase):
    def test_unlimited_runs_reach_the_ceiling(self):
        for shape in s.SPAWN_SHAPES:
            self.assertTrue(s.spawn_run(Controls(), shape, 0)["stopped_by_ceiling"])

    def test_live_limit_does_not_bound_retries(self):
        controls = Controls(max_live_agents=5)
        self.assertTrue(
            s.spawn_run(controls, "repeated retries", 0)["stopped_by_ceiling"])
        self.assertFalse(s.spawn_run(controls, "chain", 0)["stopped_by_ceiling"])

    def test_total_limit(self):
        for shape in s.SPAWN_SHAPES:
            run = s.spawn_run(Controls(max_total_agents=20), shape, 3)
            self.assertLessEqual(run["agents"], 20)

    def test_depth_limit_does_not_bound_retries(self):
        run = s.spawn_run(Controls(max_depth=3), "repeated retries", 0)
        self.assertTrue(run["stopped_by_ceiling"])
        self.assertEqual(run["depth"], 1)


class OutputTest(unittest.TestCase):
    def test_run_is_deterministic(self):
        self.assertEqual(run_demo.run(), run_demo.run())


if __name__ == "__main__":
    unittest.main()
