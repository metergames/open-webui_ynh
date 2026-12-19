# Isolated YunoHost tests

## Hosted application checks

Choose **Actions → Candidate runtime (CPU) → Run workflow → main** after reviewing the draft. This manual, read-only workflow compares the fork's main manifest with the one on `updates/open-webui`. It validates the generated YunoHost test plan with the pinned upstream parser. It never executes the candidate checkout or starts a privileged guest.

An ephemeral Debian 12 container installs PyPI wheels with a hash-pinned CPU torch build. The service runs without external network access. The test seeds a local account and chat, stops the service, copies its data, upgrades the same virtual environment, and checks the chat after both migration and migration of the offline copy. It also checks startup against empty data. Only dependency downloads require network access inside the test container.

Check the job summary for exact commits and inspect each step for failures. This covers application behavior. It skips the YunoHost scripts, real backup archives, LDAP, systemd, nginx and removal. Use the full suite below before declaring a package verified.

## YunoHost lifecycle on GitHub

Keep the fork's candidate PR open. Review its diff and copy the full 40-character head SHA. Once the workflow is on the default branch, the fork owner can choose **Actions → YunoHost lifecycle → Run workflow → main** and supply that SHA. The branch must still point to that commit. Compare both SHAs in the summary with the current PR head and base before using any results. A newer candidate needs a new run.

The workflow uses a [standard GitHub-hosted runner](https://docs.github.com/en/billing/concepts/product-billing/github-actions) only while the fork is public. No paid runner, self-hosted machine, PAT, write permission or server connection is needed. Check the GitHub-hosted runner label and public visibility before changing these guards. There is no schedule, automatic approval or deployment.

The job downloads the public package and pinned copies of [package_check](https://github.com/YunoHost/package_check/tree/f7d32cadac3cfced282decede024707fba9e6ec6) and [package_linter](https://github.com/YunoHost/package_linter/tree/8d711afdad74f9af0b6a8ae55192475dcf596557). Only a generated version, source URL and checksum change is accepted outside `.github`. The harness comes from the trusted workflow commit. Review each new upstream version before running it. The stock pip install still downloads dependencies from the internet.

The runner provisions local Incus with a copy-on-write pool. It verifies the pinned Bookworm stable appci image against the SHA-256 in `setup-incus.sh`. Check the [official image index](https://repo.yunohost.org/incus/streams/v1/images.json) when refreshing the pin. If the image has expired, the digest differs or the runner has less than 75 GiB free, investigate the setup failure. Never disable verification or switch to a paid runner as a fallback.

The hosted adapter disables the checker's automatic log sharing, remote image lookup and linter updates. Tests run with synthetic data inside an unprivileged guest without nesting. Firewall rules limit guest traffic to bridge DNS and DHCP and public web traffic. The runner uses sudo to provision Incus and networking. No backups, raw guest logs, caches or artifacts are uploaded. GitHub retains job output and the summary.

Before taking the initial snapshot, the job checks the synthetic LDAP account directly. If the image and checker disagree about the password, the job updates that test account inside the disposable guest and verifies the bind again. Application login is tested separately through Open WebUI. An unsuccessful chat setup still allows the native upgrade, backup and restore commands to run. The overall job fails if chat preservation is unverified.

Require all six test results, the expected upgrade baseline and a successful job. A failed installation blocks later checks. A setup failure or timeout gives no evidence about unexecuted tests. Run `python3 .github/integration/test_hosted.py` for offline reporting tests. These use fixtures and do not validate a package. If sanitized diagnostics are insufficient, reproduce on a disposable VM where you can privately inspect logs.

| Extra check | Evidence required |
| --- | --- |
| `removal` | The unit and installation directory are gone after removal. |
| `chat_verified_0` | The user logs in via LDAP and reads the seeded message after upgrade or restore following removal. |
| `chat_verified_1` | The same message is available after restoring onto a clean guest. |
| `domain_config` | The admin email stays intact and the allowed browser origin matches the new domain. |

The adapter is specific to this package and the pinned checker. Keep the checker's test order, command wrappers and restore loop index in sync when updating the pin. Revalidate both positive and negative results on a disposable runner. Changes to package scripts require their own reviewed test revision. Do not use a passing experiment as evidence for an unchanged release PR.

## Local alternative for detailed debugging

Use a disposable Linux VM with a local Incus or LXD daemon, a clean default project and no production credentials, mounts, users, remote clusters or network access to internal services. Only use trusted commits. The checker runs package scripts as root inside its guests, manages snapshots, changes permissions and removes software. Never point it at a working installation or expose the test domain to the internet.

Follow the [package_check prerequisites](https://github.com/YunoHost/package_check/tree/f7d32cadac3cfced282decede024707fba9e6ec6#setup). Use a supported guest image, a copy-on-write storage pool, and space for multiple guests, pip caches and backup archives. [Issue 21](https://github.com/YunoHost-Apps/open-webui_ynh/issues/21) reports a roughly 15 GB backup diff. Actual available space can exceed the [published runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).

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

The local command below uses the checker's original Incus privileges and automatic failure log sharing. Before running, disable the `log_share` call in the disposable copy of `lib/tests_coordination.sh` and review the network and guest settings. Prefer the hosted workflow for the guarded configuration.

```bash
cd "$lab/checker"
YNHDEV_BACKEND=incus DIST=bookworm YNH_BRANCH=stable ./package_check.sh "$lab/package"
```

Use `YNHDEV_BACKEND=lxd` for LXD. Run Trixie separately when an image and compatible Python environment exist. The current system Python 3.13 conflicts with the app. Record a blocked case explicitly.

1. Inspect the test plan for fresh root install, same-version upgrade, upgrade from the full baseline SHA, backup and restore, and URL changes. Inspect install, removal and reinstall results individually. Check the checker logs and result files even if the command exits zero.
2. Verify the Open WebUI page title and JSON status at `/ready` and `/health/db` via nginx. The guest probe checks systemd, waits up to ten minutes for readiness and uses only the guest's loopback port. It logs in with the checker's disposable LDAP identity, creates a chat with a known message before upgrade and backup, then logs in again and reads that message by chat ID after upgrade and each restore. It checks removal of the unit and install directory. The checker exercises restoration after removal and in a fresh guest.
3. Separately verify an unauthorized LDAP user is denied, browser cookies survive a refresh and chat streaming works through nginx. Review logs for migration errors and verify data ownership and the expected retention of data on non-purge removal. The programmatic login uses bearer sessions and does not establish browser behavior. The manifest declares no SSO integration.
4. Record VM image, Python, package SHAs, disk peak and pass, fail or skipped per test. A guest failure before seeding is no evidence of a successful migration. The checker upgrades without the normal safety backup, so test rollback separately in a disposable snapshot. Keep test logs private until sanitized. Destroy only the disposable VM after collecting results.

These community tests do not replace the official YunoHost CI verdict.
