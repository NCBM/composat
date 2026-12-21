"""Run the quick start as a reader would copy it from the README."""

import re
import runpy
from pathlib import Path


def test_readme_quick_start(tmp_path: Path) -> None:
    page = Path(__file__).resolve().parents[1] / "README.md"
    example = re.search(r"^```python\n(.+?)^```$", page.read_text(encoding="utf8"), re.MULTILINE | re.DOTALL)
    assert example and example[1].strip(), "missing Python quick start"
    script = tmp_path / "quick_start.py"
    _ = script.write_text(example[1], encoding="utf8")
    _ = runpy.run_path(str(script), run_name="__main__")
