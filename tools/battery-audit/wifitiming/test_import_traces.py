import csv
import hashlib
from pathlib import Path
import tempfile
import unittest

from import_traces import verify_lfs, write_trace


class ImportTracesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source.csv"
        self.output = self.root / "output.csv"

    def write_times(self, *times):
        with self.source.open("w", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(("No.", "Time", "Info"))
            writer.writerows((index, time, "ignored, private fields")
                             for index, time in enumerate(times))

    def test_active_window_flooring_order_and_ties(self):
        self.write_times("59.9999999", "60.001999", "60.000999", "60.001", "63",
                         "659.999999999999999999999999999999", "660")
        result = write_trace(self.source, self.output)
        self.assertEqual(self.output.read_text().splitlines(), [
            "elapsed_ms,duration_ms,window_ms",
            "0,0,600000", "1,0,600000", "1,0,600000", "3000,0,600000", "599999,0,600000",
        ])
        self.assertEqual(result["source_frames"], 7)
        self.assertEqual(result["frames_before_window"], 1)
        self.assertEqual(result["frames_at_or_after_window_end"], 1)
        self.assertEqual(result["source_backward_steps"], 1)
        self.assertEqual(result["active_tied_steps"], 1)
        self.assertEqual(result["active_gaps_gt_1000_ms"], 2)
        self.assertEqual(result["active_max_interframe_gap_ms"], 596999)

    def test_short_trace_is_reported_without_padding(self):
        self.write_times("61", "62")
        result = write_trace(self.source, self.output)
        self.assertEqual(result["frames_at_or_after_window_end"], 0)
        self.assertEqual(result["active_observed_span_ms"], 1000)
        self.assertEqual(result["active_frames"], 2)
        self.assertEqual(result["last_source_time_s"], "62")
        self.assertEqual(len(self.output.read_text().splitlines()), 3)

    def test_empty_window_and_bad_timestamp(self):
        self.write_times("30")
        result = write_trace(self.source, self.output)
        self.assertEqual(result["active_frames"], 0)
        self.assertIsNone(result["active_observed_span_ms"])
        self.write_times("NaN")
        with self.assertRaisesRegex(ValueError, "invalid Time"):
            write_trace(self.source, self.output)

    def test_lfs_pointer_matches_exact_bytes(self):
        self.source.write_bytes(b"raw trace\n")
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize 10\n"
        self.assertEqual(verify_lfs(self.source, pointer), digest)
        self.source.write_bytes(b"bad trace\n")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            verify_lfs(self.source, pointer)


if __name__ == "__main__":
    unittest.main()
