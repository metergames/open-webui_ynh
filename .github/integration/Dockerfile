# Official python:3.11-slim-bookworm, linux/amd64
FROM python@sha256:868a6a1e674d0095a1d8b8c1521a647d7fe811ce10f30a25cad6ab056e921411
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgomp1
COPY guest.py runtime.py /probe/
COPY cpu.txt /probe/
ENV HOME=/lab PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /lab
