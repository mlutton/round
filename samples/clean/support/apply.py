from pathlib import Path

Path("capacity.py").write_text('''def controller_mode(filesystem):
    return {
        "cgroup2fs": "unified",
        "cgroupfs": "legacy",
    }.get(filesystem.rstrip("\\n"), "unknown")
''', encoding="utf-8")
