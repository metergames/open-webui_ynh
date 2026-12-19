# Isolated YunoHost tests

## Hosted application checks

Choose **Actions → Candidate runtime (CPU) → Run workflow → main** after reviewing the draft. This manual, read-only workflow compares the fork's main manifest with the one on `updates/open-webui`. It validates the generated YunoHost test plan with the pinned upstream parser. It never executes the candidate checkout or starts a privileged guest.

An ephemeral Debian 12 container installs PyPI wheels with a hash-pinned CPU torch build. The service runs without external network access. The test seeds a local account and chat, stops the service, copies its data, upgrades the same virtual environment, and checks the chat after both migration and migration of the offline copy. It also checks startup against empty data. Only dependency downloads require network access inside the test container.

Check the job summary for exact commits and inspect each step for failures. This covers application behavior. It skips the YunoHost scripts, real backup archives, LDAP, systemd, nginx and removal. Use the full suite below before declaring a package verified.

## Full lifecycle checks

Use a disposable Linux VM with a local Incus or LXD daemon, a clean default project and no production credentials, mounts, users, remote clusters or network access to internal services. Only use trusted commits. The checker runs package scripts as root inside its guests, manages snapshots, changes permissions and removes software. Never point it at a working installation or expose the test domain to the internet.

Follow the [package_check prerequisites](https://github.com/YunoHost/package_check/tree/f7d32cadac3cfced282decede024707fba9e6ec6#setup). Use a supported guest image, a copy-on-write storage pool, and space for multiple guests, pip caches and backup archives. [Issue 21](https://github.com/YunoHost-Apps/open-webui_ynh/issues/21) reports a roughly 15 GB backup diff. A [standard hosted Linux runner](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) lists 14 GB of SSD. An ordinary hosted job is a poor fit. No recurring runner or paid service is configured.

## Prepare and inspect

From a full local Git clone on the automation branch, use Python 3.11 or newer. The example pairs the v0.14.3 candidate and the previous stable package. For future candidates substitute the reviewed fork draft head and the last accepted stable package SHA. Ensure both are present in local branch history.

```bash
lab="$(mktemp -d)/review"
python3 .github/integration/prepare.py "$lab" \
  65e236b7d433c45987747a418de5ee480c4c9e35 \
  e85571a4d4c72f23e2825244621b3f4c6e9bda89
git -C "$lab/package" diff -- tests.toml
git -C "$lab/checker" diff -- lib/tests.sh
python3 "$lab/checker/lib/parse_tests_toml.py" "$lab/package"
```

The preparer creates detached copies and adds tests only to those copies. It pins the checker because the checker has a pre-upgrade hook but lacks post-upgrade and restore assertions. A wrapper around its guest command helper checks data preservation. The generated suite starts with `all_users` for the LDAP permission filter. The checker also enables visitor access for proxy tests. Review the guest script and runner before proceeding. The checker fetches its linter and guest images separately.

## Execute only inside the disposable VM

```bash
cd "$lab/checker"
YNHDEV_BACKEND=incus DIST=bookworm YNH_BRANCH=stable ./package_check.sh "$lab/package"
```

Use `YNHDEV_BACKEND=lxd` for LXD. Run Trixie separately when an image and compatible Python environment exist. The current system Python 3.13 conflicts with the app. Record a blocked case explicitly.

1. Inspect the test plan for fresh root install, same-version upgrade, upgrade from the full baseline SHA, backup and restore, and URL changes. Inspect install, removal and reinstall results individually. Check the checker logs and result files even if the command exits zero.
2. Verify the Open WebUI page title and JSON status at `/ready` and `/health/db` via nginx. The guest probe checks systemd, waits up to ten minutes for readiness and uses only the guest's loopback port. It logs in with the checker's disposable LDAP identity, creates a chat with a known message before upgrade and backup, then logs in again and reads that message by chat ID after upgrade and each restore. It checks removal of the unit and install directory. The checker exercises restoration after removal and in a fresh guest.
3. Separately verify an unauthorized LDAP user is denied, browser cookies survive a refresh, chat streaming works through nginx, and a domain change preserves admin mail and CORS settings. Review logs for migration errors and verify data ownership and the expected retention of data on non-purge removal. The programmatic login uses bearer sessions and does not establish browser behavior. The manifest declares no SSO integration.
4. Record VM image, Python, package SHAs, disk peak and pass, fail or skipped per test. A guest failure before seeding is no evidence of a successful migration. The checker upgrades without the normal safety backup, so test rollback separately in a disposable snapshot. Keep test logs private until sanitized. Destroy only the disposable VM after collecting results.

The harness has been syntax-checked and the generated suite parsed. End-to-end guest execution is still required.
