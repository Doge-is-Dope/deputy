# The desktop launcher (server.py) and the docker command it runs, copied from the official image pinned by digest;
# compose.yaml runs it read-only, with no network and no capabilities, as root only to use the Docker socket.
FROM python:3.15-slim-trixie

COPY --from=docker:29.10.0-cli@sha256:34507eb5069d8be82c95dd3b6987d4250fd5fee49b82e2509b7d7a7030740d6d /usr/local/bin/docker /usr/local/bin/
ENV PYTHONDONTWRITEBYTECODE=1
COPY server.py /opt/desktop-launcher/
CMD ["python", "-I", "/opt/desktop-launcher/server.py"]
