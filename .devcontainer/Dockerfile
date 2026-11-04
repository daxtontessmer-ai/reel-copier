FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

# ffmpeg decodes and encodes the reels. tesseract reads on-screen words
# (rapidocr in the Python env is the fallback when it is absent).
# Python packages are not installed here: phase-16-cloud-1/setup_env.sh creates
# the venv and refuses OpenCV 5. OpenCV 5 breaks the person model.
RUN apt-get update \
    && export DEBIAN_FRONTEND=noninteractive \
    && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
