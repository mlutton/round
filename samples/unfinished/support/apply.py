from pathlib import Path

source = Path("dispatch.py")
source.write_text(
    source.read_text(encoding="utf-8").replace(
        "    queue.accept(priority)",
        '    queue.accept({"urgent": 1, "routine": 2}.get(priority, 2))',
    ),
    encoding="utf-8",
)
