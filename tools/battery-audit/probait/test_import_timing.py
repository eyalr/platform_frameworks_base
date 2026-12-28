import hashlib
from pathlib import Path
import tempfile
import unittest

from import_timing import convert


class ImportTimingTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.blobs = self.root / "blobs.txt"
        self.output = self.root / "timing"
        self.summary = self.root / "summary.json"
        self.write_source("Stationary/Idle/ue1_bg.csv")
        self.write_source("Stationary/Mixed/ue1.csv")

    def write_source(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        body = (
            b'\xef\xbb\xbfNo.,Time,Source,Protocol,Length,Info\r\n'
            b'1,5.0000,discard,TCP,0,"\xff,ignored"\r\n'
            b'2,4.9990,discard,TCP,32,test\r\n'
            b'3,5.0001,discard,TCP,32,test\r\n'
            b'4,5.2000,discard,TCP,32,test\r\n'
        )
        path.write_bytes(body)
        blob = hashlib.sha1(f"blob {len(body)}\0".encode("ascii") + body).hexdigest()
        with self.blobs.open("a", encoding="ascii") as file:
            file.write(f"{blob}  {name}\n")

    def test_reorders_and_crops_timestamp_only_with_ties(self):
        summary = convert(self.root, self.blobs, self.output, self.summary, 100, {1})
        self.assertEqual({row["condition"] for row in summary["traces"]}, {"idle", "mixed"})
        self.assertEqual((self.output / "ue01-idle.csv").read_text(encoding="utf-8"),
                         "elapsed_ms,duration_ms,window_ms\n0,0,100\n1,0,100\n1,0,100\n")
        trace = summary["traces"][0]
        self.assertEqual(trace["out_of_order_transitions"], 1)
        self.assertEqual(trace["same_millisecond_arrivals"], 1)
        self.assertFalse(trace["first_row_is_earliest"])
        self.assertEqual(trace["retained_packet_count"], 3)
        self.assertEqual(trace["max_interarrival_gap_ms"], 1)

    def test_full_keeps_last_event_and_short_input_rejects_uniform_window(self):
        with self.assertRaisesRegex(ValueError, "covers only"):
            convert(self.root, self.blobs, self.output, self.summary, 300)
        self.assertFalse(self.summary.exists())
        self.assertFalse(self.output.exists())
        summary = convert(self.root, self.blobs, self.output, self.summary, None)
        trace = summary["traces"][0]
        self.assertEqual(trace["retained_packet_count"], 4)
        self.assertEqual(trace["last_elapsed_ms"], 201)
        self.assertEqual(trace["window_ms"], 202)

    def test_invalid_blob_leaves_no_output(self):
        (self.root / "Stationary/Mixed/ue1.csv").write_text("No.,Time\n1,0\n2,1\n")
        with self.assertRaisesRegex(ValueError, "blob hash mismatch"):
            convert(self.root, self.blobs, self.output, self.summary, 100)
        self.assertFalse(self.summary.exists())
        self.assertFalse(self.output.exists())
