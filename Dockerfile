# Dev / CI image.
#
# WHAT THIS IS: a Python environment with all project deps installed so you
#   can edit code, run tests, and run linters inside a container.
#
# WHAT THIS IS NOT: a way to RUN the app on macOS. The app needs host
#   webcam access and macOS-only Quartz APIs for mouse/overlay, neither of
#   which exist inside Docker Desktop's Linux VM. Use `./run.sh` on the host
#   to launch the app.

FROM python:3.12-slim

# System libs OpenCV + MediaPipe + Qt need to import at all. We don't need
# the full X11/GL stack to RUN the GUI (we don't); headless libs are enough
# so `import cv2`, `import mediapipe`, `import PySide6` succeed for tests.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libglib2.0-0 \
        libgl1 \
        libegl1 \
        libfontconfig1 \
        libxkbcommon0 \
        libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install project deps up front so the layer caches across code edits.
# pyobjc lines are guarded by sys_platform == "darwin" and auto-skipped on Linux.
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt pytest==8.3.3

COPY conftest.py ./
COPY src ./src
COPY tests ./tests
COPY scripts ./scripts

# Default: run the test suite. Override with `docker run ... bash` to shell in.
CMD ["python", "-m", "pytest", "tests/", "-v"]
