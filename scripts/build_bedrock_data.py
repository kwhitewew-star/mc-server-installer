"""Build mcsi/assets/bedrock_commands.json.gz from Mojang's bedrock-samples metadata (for the console completion).

    git clone --depth 1 --filter=blob:none --sparse https://github.com/Mojang/bedrock-samples
    git -C bedrock-samples sparse-checkout set metadata
    python scripts/build_bedrock_data.py bedrock-samples

Bedrock servers do not send their command list to a console, so the app ships the one Mojang publishes.
"""

import gzip
import json
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "mcsi" / "assets" / "bedrock_commands.json.gz"


def short(v: str) -> str:
    return v[len("minecraft:"):] if v.startswith("minecraft:") else v


def main(src: str) -> None:
    root = Path(src)
    meta = json.loads((root / "metadata" / "command_modules" / "mojang-commands.json").read_text(encoding="utf-8"))
    enums = {}
    for e in meta["command_enums"]:
        vals = list(dict.fromkeys(short(v["value"]) for v in e["values"]))   # "minecraft:stone" and "stone" -> "stone"
        enums[e["name"].upper()] = vals
    commands = {}
    for c in meta["commands"]:
        commands[c["name"]] = {
            "aliases": [a["name"] if isinstance(a, dict) else a for a in c.get("aliases", [])],
            "desc": c.get("description", ""),
            "perm": c.get("permission_level", 0),
            "overloads": [[[p["name"], p["type"]["name"].upper(), bool(p["is_optional"])] for p in o["params"]]
                          for o in c["overloads"]],
        }
    try:
        version = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cs"], capture_output=True,
                                 text=True).stdout.strip()
    except OSError:
        version = ""
    data = {"source": "Mojang/bedrock-samples", "date": version, "commands": commands, "enums": enums}
    OUT.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9))
    print(f"{OUT.name}: {len(commands)} commands, {len(enums)} lists, {OUT.stat().st_size // 1024} KB ({version})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "bedrock-samples")
