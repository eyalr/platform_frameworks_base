import argparse
import contextlib
import io
import unittest

from wake_cost import ARMS, DISARM_CASES, IDLE_CASES, compare, parse_disarm, parse_gnss, parse_idle
from wake_cost import positive_cost


def gnss_rows():
    rows = []
    for i, arm in enumerate(ARMS, start=1):
        rows.append(f"{arm.title()} GNSS provider SHA-256: source-id")
        rows.append(
            f"{arm.title()},elapsed_s=3630,software_wakeups={i + 3},fifo_reports={i + 1},"
            f"total_signals={2 * i + 4},fixes_delivered=50,starts=3,stops=1,"
            "initial_software_wakeups=2,initial_fifo_reports=1")
    rows.append("All batching, deadline, delivery, failure, and stale callback checks passed.")
    return "\n".join(rows)


def disarm_rows():
    return ("version,scenario,rounds,sets,disarms,failed_disarms,wakeup_expiries,nonwakeup_expiries"
            "\n" + "\n".join(
                f"{arm},{case},6,10,3,0,{i},{2 if 'nonwakeup' in case else 0}"
                for case in DISARM_CASES for i, arm in enumerate(ARMS)))


def idle_rows():
    return "\n".join(f"{arm},{case},4,{i}" for case in IDLE_CASES for i, arm in enumerate(ARMS))


class WakeCostTest(unittest.TestCase):
    def test_gnss_counts_all_delivery_signals_after_initial_flush(self):
        [(case, units, rows)] = parse_gnss(gnss_rows())
        self.assertEqual(("GNSS steady interval", "seconds"), (case, units))
        self.assertEqual([3, 5, 7], [rows[arm].count for arm in ARMS])
        self.assertEqual(3600, rows["candidate"].exposure)
        self.assertEqual("4 software + 3 FIFO", rows["candidate"].details)

    def test_disarm_counts_wakeup_expiries(self):
        first, second = parse_disarm(disarm_rows())
        self.assertEqual([0, 1, 2], [first[2][arm].count for arm in ARMS])
        self.assertEqual("2 non-wakeup expiries", second[2]["prior"].details)

    def test_idle_cases_remain_separate(self):
        self.assertEqual(list(IDLE_CASES),
                         [case.removeprefix("JS idleness ") for case, _, _ in parse_idle(idle_rows())])

    def test_missing_duplicates_and_different_workloads_fail_comparison(self):
        cases = [
            (parse_gnss, gnss_rows().replace("fixes_delivered=50", "fixes_delivered=49", 1)),
            (parse_gnss, gnss_rows().replace("initial_fifo_reports=1", "initial_fifo_reports=9", 1)),
            (parse_disarm, disarm_rows().replace("cancel-last,6", "cancel-last,8", 1)),
            (parse_idle, idle_rows().split("\n", 1)[1]),
            (parse_idle, idle_rows() + "\nupstream,no-demand,4,0"),
        ]
        for parser, rows in cases:
            with self.subTest(parser=parser.__name__, rows=rows):
                with self.assertRaises(ValueError):
                    parser(rows)

    def test_summary_deltas_and_overlap(self):
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            compare(parse_gnss(gnss_rows()), 2.5)
        rendered = stream.getvalue()
        self.assertIn("energy and all deltas are 0 mJ", rendered)
        self.assertIn("| candidate | 7 | 4 software + 3 FIFO | 17.5 | 10 | 5 |", rendered)

    def test_cost_requires_finite_nonnegative_value(self):
        for invalid in ("bad", "-1", "NaN", "inf", "1e500"):
            with self.assertRaises(argparse.ArgumentTypeError):
                positive_cost(invalid)
        self.assertEqual(0.0, positive_cost("0"))
        self.assertEqual(1.25, positive_cost("1.25"))


if __name__ == "__main__":
    unittest.main()
