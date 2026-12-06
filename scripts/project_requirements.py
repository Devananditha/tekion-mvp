"""Print the project's declared runtime + test requirements (for a scoped pip-audit)."""

import tomllib
from pathlib import Path

d = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]
print("\n".join(d["dependencies"] + d["optional-dependencies"]["test"]))
