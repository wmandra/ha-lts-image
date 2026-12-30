# Unofficial personal image: a pinned official release plus the fork's library bumps and curated backports.
# Not affiliated with or endorsed by the Open Home Foundation. Build inputs come from scripts/image_inputs.sh.
ARG BASE_TAG=2026.10.4
FROM homeassistant/home-assistant:${BASE_TAG}

ARG BASE_TAG
# The upstream release level the bumps reach, as digits (2026.12.2 -> 20261202). Becomes the fourth part of the
# version Home Assistant reports (2026.10.4.20261202). Digits only: the alerts component needs a CalVer string.
ARG LTS_LEVEL=""
# Where the extra "LTS patch notes" entry on the About page points.
ARG PATCH_NOTES_URL="https://github.com/wmandra/ha-lts-image/releases"
LABEL org.opencontainers.image.description="Unofficial LTS-style image: official ${BASE_TAG} plus tracked library bumps and curated backports" \
      org.opencontainers.image.source="https://github.com/wmandra/ha-lts-image" \
      org.opencontainers.image.base.name="docker.io/homeassistant/home-assistant:${BASE_TAG}"

# build/overlay: files under homeassistant/ that differ in the fork (manifests, constraints, later code backports)
# build/libs.txt: the library pins the fork's requirements files changed
COPY build/overlay /tmp/overlay
COPY build/libs.txt /tmp/libs.txt
COPY build/sync_metadata.py /tmp/sync_metadata.py
COPY build/patch_frontend.py /tmp/patch_frontend.py
COPY build/strip_integrations.py /tmp/strip_integrations.py
COPY build/strip.txt /tmp/strip.txt
COPY build/disable_discovery.py /tmp/disable_discovery.py
RUN set -eu; \
    SP="$(python3 -c 'import homeassistant, os; print(os.path.dirname(os.path.dirname(homeassistant.__file__)))')"; \
    cp -a /tmp/overlay/. "$SP/"; \
    if [ -s /tmp/libs.txt ]; then \
      pip install --no-cache-dir --root-user-action=ignore -r /tmp/libs.txt -c "$SP/homeassistant/package_constraints.txt"; \
    fi; \
    python3 /tmp/sync_metadata.py /tmp/libs.txt; \
    pip check; \
    rm -rf /tmp/overlay /tmp/libs.txt /tmp/sync_metadata.py

RUN set -eu; \
    if [ -n "$LTS_LEVEL" ]; then \
      F="$(python3 -c 'import homeassistant.const as c; print(c.__file__)')"; \
      grep -q '^PATCH_VERSION: Final = "[0-9]*"$' "$F"; \
      sed -i "s/^PATCH_VERSION: Final = \"\([0-9]*\)\"$/PATCH_VERSION: Final = \"\1.${LTS_LEVEL}\"/" "$F"; \
      python3 -c 'from homeassistant.const import __version__ as v; print("version:", v)'; \
    fi

# Integrations that cannot be added (strip.txt): removed from the generated config flow, discovery and application
# credentials lists. No integration files are deleted and no libraries are uninstalled. Runs after the overlay, which
# may carry generated files of its own.
RUN set -eu; \
    python3 /tmp/strip_integrations.py /tmp/strip.txt; \
    rm -f /tmp/strip_integrations.py /tmp/strip.txt

# Discovery off: Home Assistant's discovery_flow helper, which every discovery source (zeroconf, SSDP, DHCP, USB,
# Bluetooth, MQTT) calls to start a flow, returns at once, so no "Discovered" cards appear. The listeners, scanners and
# mDNS publishing keep running. The build fails if the helper no longer looks as expected. Runs after the overlay,
# which may carry a changed copy of the helper.
RUN set -eu; \
    python3 /tmp/disable_discovery.py; \
    rm -f /tmp/disable_discovery.py

# About page: an extra "LTS patch notes (modified image)" entry right below the official Changelog.
RUN set -eu; \
    python3 /tmp/patch_frontend.py "$PATCH_NOTES_URL" "LTS patch notes (modified image)"; \
    rm -f /tmp/patch_frontend.py
