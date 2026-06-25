import unittest

from ui.resource_browser_v2.browser.scroll_coordinator import GridScrollCoordinator


class GridScrollCoordinatorTests(unittest.TestCase):
    def test_observe_tracks_direction_generation_and_active_state(self):
        coordinator = GridScrollCoordinator(last_value=100, generation=2)

        event = coordinator.observe(80)

        self.assertEqual(event.previous_value, 100)
        self.assertEqual(event.value, 80)
        self.assertEqual(event.direction, -1)
        self.assertEqual(event.generation, 3)
        self.assertTrue(coordinator.active)

    def test_finish_marks_scroll_inactive(self):
        coordinator = GridScrollCoordinator()
        coordinator.observe(20)

        coordinator.finish()

        self.assertFalse(coordinator.active)

    def test_preserve_after_layout_clamps_and_updates_last_value(self):
        coordinator = GridScrollCoordinator(last_value=10)

        target = coordinator.preserve_after_layout(300, 400)

        self.assertEqual(target, 300)
        self.assertEqual(coordinator.last_value, 300)

    def test_stabilize_target_rejects_stale_or_upward_repairs(self):
        coordinator = GridScrollCoordinator(generation=5)

        self.assertIsNone(coordinator.stabilize_target(
            requested_value=100,
            generation=4,
            direction=1,
            current_value=50,
            maximum=200,
        ))
        self.assertIsNone(coordinator.stabilize_target(
            requested_value=100,
            generation=5,
            direction=-1,
            current_value=50,
            maximum=200,
        ))

    def test_stabilize_target_repairs_downward_clamp_only(self):
        coordinator = GridScrollCoordinator(generation=5)

        self.assertEqual(coordinator.stabilize_target(
            requested_value=100,
            generation=5,
            direction=1,
            current_value=50,
            maximum=200,
        ), 100)
        self.assertIsNone(coordinator.stabilize_target(
            requested_value=100,
            generation=5,
            direction=1,
            current_value=150,
            maximum=200,
        ))


if __name__ == "__main__":
    unittest.main()
