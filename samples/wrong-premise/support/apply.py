from pathlib import Path

Path("route.py").write_text('''def route(zone):
    return zone or "central"
''', encoding="utf-8")
