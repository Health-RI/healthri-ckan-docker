<!--
SPDX-FileCopyrightText: 2024 PNED G.I.E.

SPDX-License-Identifier: CC-BY-4.0
-->

![CI](https://github.com/Health-RI/healthri-ckan-docker/actions/workflows/ci.yml/badge.svg)
![Release](https://github.com/Health-RI/healthri-ckan-docker/actions/workflows/release.yml/badge.svg)
[![GitHub contributors](https://img.shields.io/github/contributors/Health-RI/healthri-ckan-docker)](https://github.com/Health-RI/healthri-ckan-docker/graphs/contributors)
[![Contributor Covenant](https://img.shields.io/badge/Contributor%20Covenant-2.1-4baaaa.svg)](CODE_OF_CONDUCT.md)

# CKAN for GDI - User Portal

## 1. Overview

This project has two purposes:
1. Prepare a docker image for CKAN, with all extensions and configurations needed to deploy the catalogue for the User Portal.
2. Setup a development environment for testing, fixing and enhancing our customised CKAN and its extensions.

The CKAN images used are from the official CKAN [ckan-docker](https://github.com/ckan/ckan-docker-base) repo.

The services of the development stack (`docker-compose.yml`) are:

* `ckan-dev`: CKAN built from `ckan/Dockerfile.dev`, with the extensions of `src/` mounted in.
* `db`: PostgreSQL. Database files are stored in a named volume.
* `solr`: CKAN's [pre-configured Solr image](https://github.com/ckan/ckan-solr), with the schema of `ckanext-userportal`. Index data is stored in a named volume.
* `redis`: standard Redis image, used by the harvester.

CKAN and all the components are configured using environment variables. Compose reads them from `.env`
for every service. `.env` is not part of the repository: it is yours, and git ignores it. `.env.example`
lists every variable with its default and is the file to copy.

## 2. Before running locally

* Install docker with support to docker compose v2.
  * Ensure you have enough computer resources, if you are using `colima`: `colima start --arch aarch64 --vm-type=vz --mount-type=virtiofs --vz-rosetta --cpu 4 --memory 10`
* Create your `.env` from the defaults: `cp .env.example .env` (`bin/compose` does it for you when `.env` is missing).
  It starts on the `gdi_current` metadata profile; see [docs/metadata-profiles.md](docs/metadata-profiles.md) to try R8.
  Git ignores `.env`, so a credential you put in it is not committed by accident. A deployment sets the variables
  in the environment of the container instead.
  * If your clone still has a tracked `.env`, copy it before you pull (`cp .env .env.mine`): the pull that stops
    tracking it deletes an unmodified copy, and refuses to run while you have local changes in it. Put it back
    afterwards (`mv .env.mine .env`).
* Clone the extensions into `src/`: `bin/clone-extensions` (default branches) or `bin/clone-extensions v1.0.0` (a release).
  `src/` is not tracked by this repository, and an existing clone is never touched. Section 5 explains how the stack uses them.
* `ckan-dev` is built for `linux/amd64` in `docker-compose.yml`, so it also runs on Apple Silicon.
* The images run CKAN 2.11 on Python 3.11 (3.10 is end of life). A dev stack that was started on the Python 3.10
  images keeps its packages in the `site_packages`, `local_bin` and `home_dir` volumes, which would shadow the new image: stop
  it and remove them once (`bin/compose down`, then `docker volume rm <project>_site_packages <project>_local_bin
  <project>_home_dir`;
  `docker volume ls` shows the project name). Your database, Solr index and uploads are in other volumes and stay.

## 3. Useful commands

The scripts under `bin/` are thin wrappers around `docker compose -f docker-compose.yml`. Run them from
the repository root.

### 3.1. Build and start the dev environment

Use this mode if you are changing CKAN or its extensions. It reads the `.env` file for config options.

```bash
bin/compose build        # build the images
bin/install_src          # install the extensions of src/ in a one-off ckan-dev container (see section 5)
bin/compose up           # start the containers
bin/compose up -d --force-recreate ckan-dev   # re-read a changed .env
bin/restart              # restart the ckan-dev container only (a plain restart does not re-read .env)
```

### 3.2. Remove images and volumes

```bash
bin/compose down -v
```

This also deletes the dev database and the Solr index. Take a backup first if you need the data.

### 3.3. Logs

```bash
bin/compose logs -f
```

### 3.4. Run CKAN commands and re-index Solr

`bin/ckan` runs the `ckan` CLI inside the `ckan-dev` container:

```bash
bin/ckan gdi-userportal search-index rebuild
```

### 3.5. Metadata profiles

One deployment can load the existing metadata model (`gdi_current`), HealthDCAT-AP R8
(`healthdcat_r8`) or both, chosen at container start with `GDI_METADATA_PROFILES`. Select, add,
remove and roll back a profile: [docs/metadata-profiles.md](docs/metadata-profiles.md). Already
running the stack: [Updating an existing deployment](docs/metadata-profiles.md#updating-an-existing-deployment).

### 3.6. Database outage

Stopping the database must not take CKAN down for good:

```bash
bin/compose stop db     # API calls that need the database answer 500
bin/compose start db    # the same calls work again, without restarting CKAN
```

The dev server recovers on its own. The production image runs uwsgi with `--need-app`: a worker that
cannot load CKAN (a restart while the database is down) makes uwsgi exit, the platform restarts the
container, and `prerun.py` waits for the database (exiting non-zero when it gives up), until the
database is back.

### 3.7. Logs and telemetry

CKAN writes one JSON line per HTTP request (`event` `http.request`: `request_id`, `trace_id`, `method`, `route` (the
matched URL rule, never the query string), `status`, `latency_ms`, `client_ip`, `user_agent`, `user`, `api_token_id`,
`bytes`) and one JSON line per event on stdout: `harvest.job.start`, `harvest.job.finish`, `search_index.rebuild.*`,
`search_index.clear.*`, `solr_schema.summary`, `db.upgrade.start`, `db.upgrade.finish` and `api_token.write`. The
container runtime collects stdout. The code is in `ckanext/gdi_userportal/observability`.

Settings (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `OTEL_SERVICE_NAME` | `catalog-ckan` | The service name of the OpenTelemetry resource. |
| `OTEL_RESOURCE_ATTRIBUTES` | none | Extra resource attributes, for example `deployment.environment=test,service.version=<image tag>`. |
| `TRUSTED_PROXY_COUNT` | `1` | Proxies in front of CKAN that add an `X-Forwarded-For` entry. The client is the entry that many places from the right. `0` ignores the header. |
| `LOG_CLIENT_IP_MODE` | `truncate` | `truncate` keeps /24 for IPv4 and /48 for IPv6, `full` logs the address, `none` logs null. Applies to the request log and the span attributes. |
| `LOG_REQUEST_SKIP_PATHS` | static, webassets, the two health probes | Comma-separated path prefixes that are not logged. |

Credentials are redacted in every log line the extension writes (URLs with a password, `password=`, `token=`,
`Authorization:` values, bare JWTs). The query string and the token itself are never logged: the API token appears as its
id (`api_token_id`). `prerun.py` no longer prints the database URL.

Which signal lives where: spans (OpenTelemetry, one per request, client address truncated) go to AppRequests and
AppDependencies; console lines (JSON on stdout, ContainerAppConsoleLogs_CL) hold the request lines (`http.request`),
the events (`harvest.job.*`, `search_index.*`, `auth.login.failed`, `startup`, ...) and the application log records.
Join them on `trace_id` (or `request_id` for the request line). A 5xx request line carries the cause in `error`.
Run index commands as `ckan gdi-userportal search-index ...`: the core `ckan search-index` works but writes no event.

The request log is the only record of a request from CKAN. uwsgi's own request log stays off (`-L` in
`start_ckan.sh`): it would log the client address without truncation, and it would duplicate the JSON line.

## 4. Accessing the running instance

CKAN listens on the host port `CKAN_PORT_HOST` (default 5500): http://localhost:5500.

A sysadmin account is created at the first start from `CKAN_SYSADMIN_NAME`, `CKAN_SYSADMIN_PASSWORD`
and `CKAN_SYSADMIN_EMAIL` in `.env` (`ckan_admin` and `changeme` when you copied `.env.example`).

## 5. Developing an extension in `src/`

The `src/` directory is mounted into the `ckan-dev` container at `/srv/app/src_extensions`. At every
container start, `ckan/docker-entrypoint.d/00_install_local_extensions.sh` installs each
`src/ckanext-*` directory in editable mode, so an edit in `src/` is live without a rebuild. Its
requirements are installed with the security pins as constraints. After adding an extension or changing
its requirements, run `bin/restart`: the start runs the install again.

`bin/install_src` runs the same install script in a one-off container, as root and without starting
CKAN. Use it to install after a change without restarting the container.

PostgreSQL is published on `127.0.0.1:5432` for local tools only (for example `psql`). CKAN reaches the
database over the compose network as `db`, so nothing else needs the host port.

## 6. Adding an extension

The current agreement is:
* Fork the extension's repo into [GitHub Health-RI](https://github.com/Health-RI) and give it a release workflow like
  the other `healthri-ckanext-*` repositories (see *Releasing* below).
* For development, clone it into `src/ckanext-{extension}` (add it to `bin/clone-extensions` if everyone needs it).
* Configure the extension via environment variables or via a setup script. Setup scripts go into `ckan/docker-entrypoint.d/`; see the README there for the run order.
* Ensure the extension works in the dev stack (section 5).
* Add it to the production image: fetch it at its release tag and install it with uv in `ckan/Dockerfile`, as the others are.

## 7. Releasing

A release is a manual run of the *Release* workflow (Actions > Release > Run workflow). You say which part of the
version to raise (`patch`, `minor` or `major`); the workflow works out the next `vX.Y.Z` from the latest release tag,
and the first release is `1.0.0`. It builds the CKAN image from the default branch, scans it with Trivy (it fails on
CRITICAL findings), pushes it to `ghcr.io/health-ri/healthri-ckan-docker` as `X.Y.Z`, `X.Y` and the commit SHA, tags
the commit and creates the GitHub release. The tag goes up last, so a failed scan leaves no tag behind. Nothing is
deployed: roll an environment forward by changing the image tag in `healthri-infra-as-code`. Tick *Dry run* to do
everything except publishing.

The image ships the extensions at the releases named in the `ARG` lines at the top of `ckan/Dockerfile`
(`USERPORTAL_VERSION`, `DCAT_VERSION`, `FAIRDATAPOINT_VERSION`). So release in this order:

1. Release the extensions in their own repositories (`healthri-ckanext-dcat`, `healthri-ckanext-fairdatapoint`,
   `healthri-ckanext-userportal`), each with the same *Release* workflow. `healthri-ckanext-userportal` also publishes
   the Solr image, `ghcr.io/health-ri/healthri-solr`.
2. Change the three `ARG` lines to those releases and merge that.
3. Run *Release* here. The workflow refuses an `ARG` that is not a release tag or whose tag does not exist.

**Roll out the CKAN image and the Solr image of the same userportal release together.** The userportal extension in the
CKAN image generates the Solr schema that the Solr image carries. The release notes list both versions.

The first push of an image creates its package on ghcr.io as a private one; make it public once, from the package
settings of the organisation.

All Docker Compose commands in this README use Compose V2 (`docker compose`). The older V1 tool (`docker-compose`) is not supported.
See [Docker Compose](https://docs.docker.com/compose/compose-v2/) for more information.

## Copyright and license

This work is licensed under multiple licenses:

- All original source code is licensed under [AGPL-3.0-only](./LICENSES/AGPL-3.0-only.txt), copyright (c) 2006-2024 Open Knowledge Foundation and contributors.
- All documentation is licensed under [CC-BY-4.0](./LICENSES/CC-BY-4.0.txt).
- GitHub Actions workflows are licensed under [Apache-2.0](./LICENSES/Apache-2.0.txt).
- For more accurate information, check the individual files.
