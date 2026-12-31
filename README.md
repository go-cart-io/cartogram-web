# Create cartograms with go-cart.io

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL%20v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)

Use [go-cart.io](https://go-cart.io) to create a contiguous cartogram in your browser. The area of each region represents a value you supply, such as population. Neighboring regions keep their shared borders.

The `cartogram-web` repository contains the website and its API. The server calculates cartograms with the [cartogram-cpp](https://github.com/mgastner/cartogram-cpp) executable. To run the application locally with Docker, follow the [cartogram-docker setup instructions](https://github.com/go-cart-io/cartogram-docker).

## Map storage and analytics

With daily cleanup, an unshared preview usually remains available for 24–48 hours. Opening the preview again does not extend storage. Selecting **Share**, visiting a shared link, or loading an embedded map extends storage for about a year from the most recent action.

A shared map needs both its PostgreSQL record and its files in `data/userdata`. Follow the [backup and recovery checklist](docs/analytics.md#check-backup-coverage) to verify that both can be restored together.

The site loads Google Analytics 4 (GA4) only with the visitor’s consent and a valid measurement ID. All map features work without analytics.

Before enabling analytics, [verify the GA4 settings](docs/analytics.md#configure-and-verify-ga4) and [check which Google Analytics destinations Nginx allows](docs/analytics.md#deploy-the-regional-analytics-policy). Updating the web image leaves the host’s Nginx configuration unchanged.

## Development

See the [Developer Guide](https://guides.go-cart.io/#/developers) for development setup and contribution guidelines.

| Directory | Contents |
| --- | --- |
| [`frontend/`](frontend/) | Vue components for creating and viewing cartograms |
| [`internal/`](internal/) | Flask application, API, page templates, and map storage |
| [`tools/`](tools/) | Build, release, and maintenance scripts |
| [`deploy/nginx/`](deploy/nginx/) | Nginx configuration for the analytics frame and browser security policy |

### Update the cartogram executable

Run `bash tools/pull-executable.sh` from the repository root to download the Linux AMD64 and ARM64 binaries for the version in [`internal/executable/release-tag.txt`](internal/executable/release-tag.txt). The release workflow uses the same file.

- To select a specific [cartogram-cpp release](https://github.com/mgastner/cartogram-cpp/releases), edit the tag file before running the script.
- To download the latest release and update the tag file automatically, run `bash tools/pull-executable.sh --latest`.

## Releases and deployment

**Merging a pull request into `main` does not publish an image or deploy code to go-cart.io.**

Anyone with write access to `cartogram-web` can start the **Build, Publish, Release** workflow manually. See [`docker-publish.yml`](.github/workflows/docker-publish.yml) for the workflow definition.

### How the version is chosen

The workflow runs [semantic-release](https://semantic-release.gitbook.io/semantic-release) to decide whether to create a release. The tool reads [commit messages](https://www.conventionalcommits.org/) since the previous release and selects the largest applicable version increase.

| Change | Release type | Example starting from `4.6.0` |
| --- | --- | --- |
| Bug fix (`fix:`) | Patch | `4.6.1` |
| New feature (`feat:`) | Minor | `4.7.0` |
| Breaking change marked with `BREAKING CHANGE:` | Major | `5.0.0` |

The [release configuration](.releaserc) uses `main` for stable releases and `dev` for prereleases. When no commit warrants a release, the workflow skips image publication and deployment.

### Publish a release without deploying

In GitHub Actions, open [**Build, Publish, Release**](https://github.com/go-cart-io/cartogram-web/actions/workflows/docker-publish.yml) and select **Run workflow**. Choose `main`, leave **Update docker image on go-cart.io server** unchecked, and run the workflow.

To publish from the command line instead, sign in with `gh auth login` and run the equivalent [GitHub CLI command](https://cli.github.com/manual/gh_workflow_run) from the repository root.

```sh
gh workflow run docker-publish.yml --ref main -f update-server=false
```

For a new version, the workflow creates a [GitHub release](https://github.com/go-cart-io/cartogram-web/releases) with release notes, then builds and publishes a Docker image for Linux AMD64 and ARM64. **Publishing from `main` also updates `gocartio/cartogram-web:latest`**, even with `update-server=false`. Check the [Docker Hub tags](https://hub.docker.com/r/gocartio/cartogram-web/tags) and record the version and image digest before deployment.

### Deploy or roll back the web service

> [!WARNING]
> **Both deployment workflows can interrupt database access.** The [publish script](tools/docker-publish.sh) sets `update-server=true` to deploy a newly published image. The [revert script](tools/revert-version.sh) starts the [rollback workflow](.github/workflows/revert-version.yml).
>
> During deployment or rollback, the server step resets the `cartogram-docker` checkout to `origin/main`, discarding local changes to tracked files. The step then runs Docker Compose for the entire stack and prunes unused images. A change to the Compose file can cause Docker to recreate the PostgreSQL container even during a rollback. See [issue #67](https://github.com/go-cart-io/cartogram-web/issues/67).

To update only the web service, start in the reviewed `cartogram-docker` checkout on the server.

1. Record the current web image and configuration for rollback.
2. Check that PostgreSQL and Redis are healthy and record their container IDs.
3. Review database migrations because the [web container applies pending migrations at startup](tools/entrypoint.sh).

Set the variable `VERSION` to the verified Docker image tag. For example, use `VERSION=4.6.0` for GitHub release `v4.6.0`.

The commands below add the colon when setting `TAG` and [update only the web service](https://docs.docker.com/compose/how-tos/production/). In the example, Docker Compose uses `gocartio/cartogram-web:4.6.0`.

```sh
(
  export TAG=":${VERSION:?Set VERSION to the verified Docker tag}"
  docker compose -f docker-compose.yml pull web &&
    docker compose -f docker-compose.yml up -d --no-deps web
)
```

To roll back, first confirm that the previous image supports the current database schema. Restore the matching web configuration and repeat the web-only deployment with the previous version. Switching images does not undo database migrations or restore map files.

After either operation, verify the running version, open a saved map, and confirm that PostgreSQL and Redis are healthy and still have the same container IDs.

## Funding

Development of this software has been supported by the Ministry of Education, Singapore, under its Academic Research Fund Tier 2 (EP2) programme (Award No. MOE-T2EP20221-0007). The views expressed in this repository are those of the authors and do not necessarily reflect the views of the Ministry of Education, Singapore.
