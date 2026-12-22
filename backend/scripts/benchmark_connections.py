"""Small synthetic connection judgments. No Vault access or persistent index."""
import json
from pathlib import Path
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import knowledge_map as km


# Each pair is one judgment. Edges between different pairs are unexpected.
CASES = (
    ("cross_collection", True,
     ("Journal/2026-01-01", "Repair leaking orchard irrigation valves"),
     ("Library/Water systems", "Orchard irrigation valves maintenance")),
    ("title", True,
     ("Library/Wind turbine gearbox inspection", "bearings"),
     ("Library/Wind turbine gearbox repair", "lubrication")),
    ("recurring_vocabulary", False,
     ("Journal/2026-01-02", "Morning checklist review agenda. Dentist appointment"),
     ("Journal/2026-01-03", "Morning checklist review agenda. Paint fence")),
    ("series_title", False,
     ("Library/Field Dispatch Monthly Bulletin - Coral reefs", "polyps"),
     ("Library/Field Dispatch Monthly Bulletin - Medieval armor", "chainmail")),
)


def evaluate(cases=CASES):
    nodes, terms, targets = [], [], []
    expected = set()
    for _, useful, left, right in cases:
        if useful:
            expected.add((len(nodes), len(nodes) + 1))
        for path, text in (left, right):
            words, links, _ = km.features(text)
            nodes.append({"path": path + ".md"})
            terms.append(words)
            targets.append(links)
    graph = km.graph(nodes, terms, targets, time.monotonic() + 5)
    pairs = {(edge["a"], edge["b"]) for edge in graph["edges"] if not edge["linkedFrom"]}
    connected = {edge[key] for edge in graph["edges"] for key in ("a", "b")}
    return {
        "useful": len(expected & pairs),
        "missed": len(expected - pairs),
        "unexpected": len(pairs - expected),
        "isolated": len(nodes) - len(connected),
        "suggested": [label for i, (label, *_) in enumerate(cases) if (2 * i, 2 * i + 1) in pairs],
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), sort_keys=True))
