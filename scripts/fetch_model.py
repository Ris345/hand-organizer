"""Download the MediaPipe HandLandmarker model file on first run."""
import hashlib
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.config import MODEL_PATH, MODEL_URL


def main() -> None:
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    if MODEL_PATH.exists():
        print(f"ok, already have {MODEL_PATH}")
        return
    print(f"downloading {MODEL_URL}")
    tmp = MODEL_PATH.with_suffix(".task.part")
    urllib.request.urlretrieve(MODEL_URL, tmp)
    sha = hashlib.sha256(tmp.read_bytes()).hexdigest()
    tmp.rename(MODEL_PATH)
    print(f"saved {MODEL_PATH}  sha256={sha[:12]}…  bytes={MODEL_PATH.stat().st_size}")


if __name__ == "__main__":
    main()
