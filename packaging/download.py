import shutil
import time
import urllib.request
from pathlib import Path


def download(url: str, destination: Path) -> None:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    started = time.monotonic()
    request = urllib.request.Request(url, headers={"User-Agent": "MyAI-packaging"})
    with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as output:
        shutil.copyfileobj(response, output, length=1024 * 1024)
    temporary.replace(destination)
    elapsed = max(time.monotonic() - started, 0.001)
    mb = destination.stat().st_size / 1e6
    print(f"Downloaded {destination.name}: {mb:.2f} MB in {elapsed:.2f}s ({mb / elapsed:.2f} MB/s)", flush=True)
