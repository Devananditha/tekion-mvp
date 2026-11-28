import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from app.domain.scenario import build_scenario
out=Path(__file__).resolve().parents[1]/"data"/"scenario.json"
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(build_scenario(),indent=2),encoding="utf-8")
print(out)
