"""Create a portable, offline authoring workspace using the bundled curriculum."""
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1] / "backend/app/curriculum_data"
lessons = json.loads((root / "recipe-lessons.json").read_text())
entries = []
for module in json.loads((root / "modules.json").read_text()):
    content = [{k: v for k, v in lesson.items() if k not in ("code", "module")}
               for lesson in lessons if lesson["module"] == module["name"]]
    entries.append({"module": {**module, "lessons": content}, "revision": 0, "hasDraft": False,
                    "publishedIds": [lesson["id"] for lesson in content]})
template = (root / "editor.html").read_text()
args.output.write_text(template.replace('application/json">null</script>',
                                        'application/json">' + json.dumps(entries).replace("<", "\\u003c") + '</script>'))
