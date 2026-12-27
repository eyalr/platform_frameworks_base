#!/usr/bin/env python3
"""Check the native test patch and replay the exact before/after width methods."""

import argparse
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE_PATH = Path("src/com/android/launcher3/views/RecyclerViewFastScroller.java")
TEST_PATH = Path(
    "tests/multivalentTests/src/com/android/launcher3/views/RecyclerViewFastScrollerTest.kt"
)
STOCK = "66ce703964db82d16806b67231c3b84677de5105"
FORK = "0c12fe8539cac7ea7f375064648055bf6da28180"
PATCHED = "622271e8c8935e06312ca94044f95643c7c907ab"
TEST = "4e0d156aca8e207bbfefc2ac27805ace075a0d2c"


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True)


def verify(path, blob):
    actual = run("git", "hash-object", path).strip()
    if actual != blob:
        raise SystemExit(f"{path}: expected {blob}, found {actual}")
    return path.read_text()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fork", type=Path, help="pinned c59b50a Launcher3 checkout or fast-scroller file")
    parser.add_argument("stock", type=Path, help="pinned pre-fix Launcher3 checkout or fast-scroller file")
    parser.add_argument("fixture", type=Path, help="everydayframes directory containing the Java replay")
    args = parser.parse_args()
    fork = args.fork / SOURCE_PATH if args.fork.is_dir() else args.fork
    stock = args.stock / SOURCE_PATH if args.stock.is_dir() else args.stock
    before = verify(stock, STOCK)
    fork_text = verify(fork, FORK)
    fixture = args.fixture
    if not (fixture / "verify_fast_scroll.py").is_file():
        fixture = fixture / "deliver"
    methods = runpy.run_path(str(fixture / "verify_fast_scroll.py"))["methods"]
    template = (fixture / "FastScrollReplay.java.in").read_text()
    patch = HERE / "fast-scroller-android-regression.patch"

    with tempfile.TemporaryDirectory(prefix="launcher-fast-scroller-test-") as temp:
        checkout = Path(temp)
        subject = checkout / SOURCE_PATH
        subject.parent.mkdir(parents=True)
        subject.write_bytes(fork.read_bytes())
        run("git", "apply", "--check", patch, cwd=checkout)
        run("git", "apply", patch, cwd=checkout)
        patched = verify(subject, PATCHED)
        verify(checkout / TEST_PATH, TEST)

        # Removing the accessor and its imports must recover the whole original
        # production file byte for byte.
        seam = (
            "    @VisibleForTesting\n"
            "    @Nullable\n"
            "    ObjectAnimator getWidthAnimator() {\n"
            "        return mWidthAnimator;\n"
            "    }\n\n"
        )
        restored = patched.replace(seam, "", 1).replace(
            "import androidx.annotation.Nullable;\nimport androidx.annotation.VisibleForTesting;\n",
            "",
            1,
        )
        assert restored == fork_text
        print("PASS pinned patch, production test accessor only, no behavioral changes", flush=True)
        replay = checkout / "FastScrollReplay.java"
        replay.write_text(
            template.replace("/* BEFORE */", methods(before))
            .replace("/* AFTER */", methods(patched))
        )
        subprocess.run(["java", str(replay), "--verify-only"], check=True)


if __name__ == "__main__":
    main()
