# SPDX-FileCopyrightText: 2006-2024 Open Knowledge Foundation and contributors
# SPDX-FileContributor: PNED G.I.E.
# SPDX-FileContributor: Stichting Health-RI
#
# SPDX-License-Identifier: AGPL-3.0-only

# uv is a build stage of its own, so that Dependabot (which updates FROM lines) keeps its version current.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# CKAN 2.11 on Python 3.11 (3.10 is end of life).
FROM ckan/ckan-base:2.11.8-py3.11

# uv installs the Python packages: it is much faster than pip. It lives in /opt/uv and not in /usr/local/bin,
# because the development stack mounts a volume over that directory. UV_PIP_SYSTEM_PYTHON installs into the Python
# of the image, which only root can write, so the installs below run as root.
COPY --from=uv /uv /opt/uv/uv
ENV PATH="/opt/uv:${PATH}" \
    UV_PIP_SYSTEM_PYTHON=1 \
    UV_NO_CACHE=1 \
    UV_LINK_MODE=copy

USER root
RUN chown -R ckan:ckan-sys ${APP_DIR}
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_SRC=${APP_DIR}/src

# The layers below are ordered by how often they change, so a rebuild from cache only redoes what changed: the
# pins and the upstream extensions (rarely), then the Health-RI extensions (every release of one), then the
# operating system packages (always rebuilt by a release, see APT_CACHE_BUST), then the configuration.

# Security pins (certifi, PyJWT and others; see requirements-pins.txt for the CVEs).
# The pins are installed first (--no-deps: only the pins). Every later install is constrained by the same file, so no
# plugin can move a pin; a last step checks that none did.
COPY --chown=ckan-sys:ckan-sys requirements-pins.txt ${APP_DIR}/

# The upstream extensions. ckanext-scheming and ckanext-fluent are pinned to commits, not to a release tag. The
# scheming commit is the merge of PR #459 (CKAN 2.12 support) and the fluent one carries the 2.12 support (PR #62)
# and its text-empty fix (PR #64). They are chosen ahead of the CKAN upgrade: the image still runs CKAN 2.11, so
# nothing at runtime needs them yet. The scheming commit is 50 commits past the 3.1.0 tag; among them is
# nested repeating_subfields in the web form (PR #446), which the generated schemas use.
#
# uv installs editable only from a directory, not from a git URL: each extension that is installed editable (its
# source stays in ${PIP_SRC}, next to CKAN) is fetched at its tag or commit first. A shallow fetch of one ref works
# for a tag and for a commit.
#
# The requirements of the extensions are installed as well, without their editable git lines: the requirements of
# ckanext-fluent name ckanext-scheming at the head of its default branch, which would replace the commit pinned
# below (and uv refuses editable git requirements). The old pip build did replace it.
RUN set -eux; \
    fetch() { \
        git init --quiet "${PIP_SRC}/$1"; \
        git -C "${PIP_SRC}/$1" remote add origin "$2"; \
        git -C "${PIP_SRC}/$1" fetch --quiet --depth 1 origin "$3"; \
        git -C "${PIP_SRC}/$1" checkout --quiet FETCH_HEAD; \
    }; \
    fetch ckanext-dataset-series https://github.com/ckan/ckanext-dataset-series.git v0.1.1; \
    fetch ckanext-harvest https://github.com/ckan/ckanext-harvest.git v1.6.2; \
    fetch ckanext-fluent https://github.com/ckan/ckanext-fluent.git eb5581ac952cd1d0d3ceac78b43adb97e7068895; \
    uv pip install --only-binary :all: --no-deps \
        -r "${APP_DIR}/requirements-pins.txt"; \
    uv pip install --upgrade -c "${APP_DIR}/requirements-pins.txt" pip "setuptools<82,>=44.1.0" wheel; \
    uv pip install -c "${APP_DIR}/requirements-pins.txt" \
        -e "${PIP_SRC}/ckanext-dataset-series" \
        -e "${PIP_SRC}/ckanext-harvest" \
        'ckanext-scheming[requirements] @ git+https://github.com/ckan/ckanext-scheming.git@ea79dc58bf1b0019e4336c5d2c2925aa9d7f39ed' \
        -e "${PIP_SRC}/ckanext-fluent"; \
    for requirement in \
        ckanext-dataset-series \
        ckanext-harvest \
        ckanext-fluent \
    ; do \
        req_file="${APP_DIR}/src/${requirement}/requirements.txt"; \
        if [ -f "${req_file}" ]; then \
            grep -vE '^[[:space:]]*-e[[:space:]]+git\+' "${req_file}" > /tmp/requirements.txt || true; \
            if [ -s /tmp/requirements.txt ]; then \
                uv pip install -c "${APP_DIR}/requirements-pins.txt" -r /tmp/requirements.txt; \
            fi; \
        fi; \
    done; \
    uv pip install -c "${APP_DIR}/requirements-pins.txt" \
        pytest-ckan \
        'factory-boy>=2'; \
    chown -R ckan:ckan-sys \
        "${PIP_SRC}/ckanext-dataset-series" \
        "${PIP_SRC}/ckanext-harvest" \
        "${PIP_SRC}/ckanext-fluent"; \
    uv pip check

# The extensions of Health-RI this image ships: release tags (vX.Y.Z) of their repositories, fetched and installed
# editable like the upstream ones. The release workflow refuses anything else, and names these versions in the
# release notes. The ARG lines sit here so that changing one only invalidates this layer and the ones after it.
ARG USERPORTAL_VERSION=v1.0.2
ARG DCAT_VERSION=v1.0.1
ARG FAIRDATAPOINT_VERSION=v1.0.1
# A tag can be moved (a release is done again), and Docker caches this layer by its text, so a cached build would keep
# the code of the old tag. The release workflow passes a new EXTENSIONS_CACHE_BUST for every run: the layer is fetched again.
ARG EXTENSIONS_CACHE_BUST=
RUN echo "extensions cache bust: ${EXTENSIONS_CACHE_BUST}"; \
    set -eux; \
    fetch() { \
        git init --quiet "${PIP_SRC}/$1"; \
        git -C "${PIP_SRC}/$1" remote add origin "$2"; \
        git -C "${PIP_SRC}/$1" fetch --quiet --depth 1 origin "$3"; \
        git -C "${PIP_SRC}/$1" checkout --quiet FETCH_HEAD; \
    }; \
    fetch ckanext-userportal https://github.com/Health-RI/healthri-ckanext-userportal.git "${USERPORTAL_VERSION}"; \
    fetch ckanext-dcat https://github.com/Health-RI/healthri-ckanext-dcat.git "${DCAT_VERSION}"; \
    fetch ckanext-fairdatapoint https://github.com/Health-RI/healthri-ckanext-fairdatapoint.git "${FAIRDATAPOINT_VERSION}"; \
    uv pip install -c "${APP_DIR}/requirements-pins.txt" \
        -e "${PIP_SRC}/ckanext-userportal" \
        -e "${PIP_SRC}/ckanext-dcat" \
        -e "${PIP_SRC}/ckanext-fairdatapoint"; \
    for requirement in \
        ckanext-userportal \
        ckanext-dcat \
        ckanext-fairdatapoint \
    ; do \
        req_file="${APP_DIR}/src/${requirement}/requirements.txt"; \
        if [ -f "${req_file}" ]; then \
            grep -vE '^[[:space:]]*-e[[:space:]]+git\+' "${req_file}" > /tmp/requirements.txt || true; \
            if [ -s /tmp/requirements.txt ]; then \
                uv pip install -c "${APP_DIR}/requirements-pins.txt" -r /tmp/requirements.txt; \
            fi; \
        fi; \
    done; \
    chown -R ckan:ckan-sys \
        "${PIP_SRC}/ckanext-userportal" \
        "${PIP_SRC}/ckanext-dcat" \
        "${PIP_SRC}/ckanext-fairdatapoint"; \
    uv pip check; \
    uv pip freeze | tr 'A-Z_' 'a-z-' | sort > /tmp/frozen; \
    grep -vE '^[[:space:]]*(#|$)' "${APP_DIR}/requirements-pins.txt" | tr 'A-Z_' 'a-z-' | while IFS= read -r pin; do \
        grep -qxF "$pin" /tmp/frozen || { echo "pin moved or missing: $pin"; exit 1; }; \
    done; \
    rm /tmp/frozen

### Debian packages, cron and supervisor for the harvester.
# The base image is rebuilt rarely, so Debian security fixes (libexpat1 and others) trail it: upgrade its packages.
# Docker caches this layer by its text, so a cached build would keep an old upgrade for as long as the cache lives:
# the release workflow passes a new APT_CACHE_BUST for every run, which rebuilds this layer (and only the cheap
# ones after it) with the current packages.
# Kernel headers are useless in a container and their fixes ship as new packages that upgrade skips, so remove them.
ARG APT_CACHE_BUST=
# hadolint ignore=DL3005
RUN echo "apt cache bust: ${APT_CACHE_BUST}" \
    && apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get purge -y --auto-remove linux-headers-amd64 \
    && apt-get install -y --no-install-recommends \
    cron \
    supervisor \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /var/log/ckan/std /var/log/supervisor /etc/supervisor/conf.d \
    && chown -R ckan:ckan-sys /var/log/ckan /var/log/supervisor /etc/supervisor/conf.d

# Config cron job for harvesting
COPY config/supervisord.conf /etc/supervisord.d/ckan.conf
COPY config/crontab /etc/cron.d/ckan-cron
# Outside /srv/app and /usr/local: the dev volumes cover those paths, so an updated script would not reach them.
COPY setup/cron_lock.py /opt/gdi/cron_lock.py


COPY --chown=ckan-sys:ckan-sys docker-entrypoint.d/* /docker-entrypoint.d/
COPY --chown=ckan-sys:ckan-sys patches ${APP_DIR}/patches
COPY --chown=ckan-sys:ckan-sys setup/prerun.py ${APP_DIR}
COPY setup/start_ckan_common.sh setup/start_ckan.sh ${APP_DIR}/

USER ckan

RUN for d in $APP_DIR/patches/*; do \
    if [ -d $d ]; then \
    for f in `ls $d/*.patch | sort -g`; do \
    cd $SRC_DIR/`basename "$d"` && echo "$0: Applying patch $f to $SRC_DIR/`basename $d`"; patch -p1 < "$f" ; \
    done ; \
    fi ; \
    done

USER root
