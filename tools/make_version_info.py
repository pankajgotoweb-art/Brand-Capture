"""Generate version_info.txt for PyInstaller from version_info_template.txt.

Run from the repository root (works on Windows and Linux):
    python tools/make_version_info.py            # writes build/version_info.txt
    python tools/make_version_info.py --numeric  # prints e.g. 1.0.0.1 only

The version comes from APP_VERSION in app_version.py. Non-numeric parts such as
"-beta.1" are dropped for the four-part numeric file version, and the original
string is kept for the display version.
"""

import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_PATH = os.path.join(REPO_ROOT, "version_info_template.txt")
OUTPUT_PATH = os.path.join(REPO_ROOT, "build", "version_info.txt")


def main():
    sys.path.insert(0, REPO_ROOT)
    from app_version import APP_VERSION

    numbers = [int(part) for part in re.findall(r"\d+", APP_VERSION)[:4]]
    if not numbers:
        raise SystemExit("APP_VERSION has no numeric parts: %r" % APP_VERSION)
    numbers += [0] * (4 - len(numbers))
    filevers = ", ".join(str(n) for n in numbers)

    if "--numeric" in sys.argv[1:]:
        print(".".join(str(n) for n in numbers))
        return

    with open(TEMPLATE_PATH, "r", encoding="utf-8") as handle:
        text = handle.read()

    text = text.replace("{FILEVERS}", filevers)
    text = text.replace("{VERSION_STR}", APP_VERSION)

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)

    print("Wrote %s (version %s, file version %s)" % (OUTPUT_PATH, APP_VERSION, filevers))


if __name__ == "__main__":
    main()
