from pathlib import Path


def read_settings(name):
    path = Path(name + ".json")
    return {"mode": "offline", "source": str(path)}
