import sys


def test_floods_output():
    line = "x" * 1023 + "\n"
    for _ in range(100_000):  # ~100 MB to the log
        sys.stdout.write(line)
    raise AssertionError("flood done")
