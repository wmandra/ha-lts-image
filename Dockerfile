# Unofficial personal image: a pinned official release plus the fork's library bumps and curated backports.
# Not affiliated with or endorsed by the Open Home Foundation. Build inputs come from scripts/image_inputs.sh.
ARG BASE_TAG=2026.10.4
FROM homeassistant/home-assistant:${BASE_TAG}

ARG BASE_TAG
LABEL org.opencontainers.image.description="Unofficial LTS-style image: official ${BASE_TAG} plus tracked library bumps and curated backports" \
      org.opencontainers.image.source="https://github.com/wmandra/ha-lts-image" \
      org.opencontainers.image.base.name="docker.io/homeassistant/home-assistant:${BASE_TAG}"

# build/overlay: files under homeassistant/ that differ in the fork (manifests, constraints, later code backports)
# build/libs.txt: the library pins the fork's requirements files changed
COPY build/overlay /tmp/overlay
COPY build/libs.txt /tmp/libs.txt
COPY build/sync_metadata.py /tmp/sync_metadata.py
RUN set -eu; \
    SP="$(python3 -c 'import homeassistant, os; print(os.path.dirname(os.path.dirname(homeassistant.__file__)))')"; \
    cp -a /tmp/overlay/. "$SP/"; \
    if [ -s /tmp/libs.txt ]; then \
      pip install --no-cache-dir --root-user-action=ignore -r /tmp/libs.txt -c "$SP/homeassistant/package_constraints.txt"; \
    fi; \
    python3 /tmp/sync_metadata.py /tmp/libs.txt; \
    pip check; \
    rm -rf /tmp/overlay /tmp/libs.txt /tmp/sync_metadata.py
