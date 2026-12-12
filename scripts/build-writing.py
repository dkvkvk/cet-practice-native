"""Build the offline task index from the verified single-paper export."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
papers = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "web/content/papers"
tasks = []
for path in sorted(papers.glob("*.json"), reverse=True):
    paper = json.loads(path.read_text("utf8"))
    for item in paper["tasks"]:
        small = paper["exam"] == "kaoyan" and item == next((q for q in paper["tasks"] if q["type"] == "writing"), None) and sum(q["type"] == "writing" for q in paper["tasks"]) > 1
        tasks.append(dict(item, paper_key=paper["paper_key"], exam=paper["exam"], title=paper["title"],
                          year=paper["title"][:4], taskType="small" if small else item["type"]))
if len(tasks) != 491:
    raise ValueError("Expected all 491 tasks from v1.5.0")
for directory in ("web", "qt_desktop/assets"):
    (root / directory / "writing-tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, separators=(",", ":")), "utf8")
(root / "qt_desktop/assets/writing-guide.json").write_bytes((root / "web/writing-guide.json").read_bytes())
