import csv
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from replay import Background, HEADER, compare, eligible, load_events, offsets, summarize


def direct(intervals, window):
    """Merge clipped intervals using transitions of the running overlap count."""
    boundaries = {}
    for start, end in intervals:
        start, end = max(0, start), min(window, end)
        if end > start:
            boundaries[start] = boundaries.get(start, 0) + 1
            boundaries[end] = boundaries.get(end, 0) - 1
    wall = count = overlaps = previous = 0
    for at, change in sorted(boundaries.items()):
        if overlaps:
            wall += at - previous
        elif change > 0:
            count += 1
        overlaps += change
        previous = at
    return wall, count


class ReplayTest(unittest.TestCase):
    def test_background_matches_direct_union_with_ties_and_clipping(self):
        random = Random(610217)
        for _ in range(5000):
            window = random.randint(1, 80)
            packets = sorted(random.randint(-10, window + 10) for _ in range(random.randrange(25)))
            tail = random.randint(1, 12)
            noise = [(at, at + tail) for at in packets]
            injected = sorted((at, at + random.randint(1, 15)) for at in
                              (random.randint(-10, window + 10)
                               for _ in range(random.randrange(10))))
            shift = random.randint(-6, 6)
            before = direct(noise, window)
            combined = direct(noise + [(a + shift, b + shift) for a, b in injected], window)
            expected = tuple(total - original for total, original in zip(combined, before))
            self.assertEqual(expected, Background(packets, tail, window).measure(injected, shift))

    def test_touches_both_neighbors_without_another_activation(self):
        self.assertEqual((10, -1), Background((0, 20), 10, 40).measure([(10, 20)], 0))

    def test_placements_preserve_full_tail(self):
        points = offsets(900000, 160000, 15000)
        self.assertEqual((120, 15000, 725000), (len(set(points)), points[0], points[-1]))
        steps = {right - left for left, right in zip(points, points[1:])}
        self.assertLessEqual(max(steps) - min(steps), 1)

    def test_declared_empty_work_and_all_transfers_preserved(self):
        with TemporaryDirectory() as directory:
            events = Path(directory) / "events.csv"
            with events.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(HEADER)
                writer.writerows([
                    ("retry", "upstream", 10, 25, 100, "network"),
                    ("retry", "upstream", 20, 0, 0, "alarm"),
                    ("retry", "fork", 0, 0, 0, "none"),
                    ("retry", "candidate", 10, 75, 200, "network"),
                ])
            events.with_name("scenarios.csv").write_text("scenario,window_ms\nidle,400\n")
            workloads = load_events([events])
            self.assertEqual([], workloads["idle"]["upstream"])
            self.assertEqual([], workloads["retry"]["fork"])
            self.assertEqual(100, workloads["retry"]["upstream"][0].bytes)
            self.assertEqual(2, len(workloads["retry"]["upstream"]))
            self.assertEqual(75, workloads["retry"]["candidate"][0].duration)

    def test_energy_delta_includes_activation_and_wall(self):
        result = summarize(compare((6000, 2), (5000, 1), 300, 100, "matched"))
        self.assertEqual(-400, result["mean_energy_delta_mj"])
        self.assertEqual(400, result["mean_absolute_energy_delta_mj"])
        self.assertEqual(1, result["energy_reduced"])
        self.assertEqual(0, result["energy_worse"])

    def test_no_energy_comparison_for_functional_recovery(self):
        result = summarize(compare((5000, 1), (6000, 2), 300, 100, "recovery"))
        self.assertEqual("", result["mean_energy_delta_mj"])
        self.assertEqual(1, result["activations_worse"])
        self.assertEqual("", result["energy_worse"])

    def test_recovery_scope(self):
        scenario = "ike_application_queued_replacement_500ms"
        self.assertEqual("recovery", eligible(scenario, "upstream", set()))
        self.assertEqual("matched", eligible(scenario, "fork", set()))
        self.assertEqual("recovery", eligible("dhcp-roam-infinite", "fork", {"dhcp-roam-infinite"}))
