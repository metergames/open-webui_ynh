# Open WebUI 0.11.3 to 0.14.3 review

This assessment covers packaging baseline [e85571a](https://github.com/YunoHost-Apps/open-webui_ynh/commit/e85571a4d4c72f23e2825244621b3f4c6e9bda89) and [the fork's manifest bump](https://github.com/metergames/open-webui_ynh/commit/65e236b7d433c45987747a418de5ee480c4c9e35). It records source and dependency checks. YunoHost lifecycle tests remain outstanding.

## What was verified

The [December 18 release](https://github.com/open-webui/open-webui/releases/tag/v0.14.3) includes security fixes. The exact GitHub tag archive hashed to `7c1e6c4295e036f2e130a3c5cc683b5808c30f0cf93693a569b5f13921c22d01`. The 0.11.3 archive also matched its existing digest. The [PyPI wheel](https://pypi.org/project/open-webui/0.14.3/) was available and unyanked. Both scripts read the manifest and strip the YunoHost revision before installing the PyPI release. The systemd command still matches [the upstream CLI](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/__init__.py). The manifest digest covers the GitHub archive only. pip resolves the runtime and its dependencies separately.

**Blocked on stock Python 3.13.** Both versions' PyPI metadata and [pyproject.toml](https://github.com/open-webui/open-webui/blob/v0.14.3/pyproject.toml) specify `>=3.11,<3.13.0a1`. [Debian 13](https://packages.debian.org/trixie/python/python3) uses 3.13. Installation creates a system-Python venv and upgrade retains it. See [issue 28](https://github.com/YunoHost-Apps/open-webui_ynh/issues/28). Test an explicitly supported interpreter with a managed lifecycle or wait for upstream support. Cover venv recreation, old data, restoration after a distribution upgrade and rollback. Do not bypass Requires-Python.

## High-priority review

- **Chat migration.** The [migration](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/migrations/versions/5e7a2c9d4b13_move_chat_history_to_chat_message.py) moves messages out of chat history. The comparison identified 40 touched migration files, including changes to authentication and sessions. Verify upgrades with existing chats and logins. Inspect a consistent backup of the database, uploaded files and key material. Test recovery from a pre-upgrade backup before release. A version downgrade alone cannot demonstrate recovery.
- **Readiness and permissions.** Install, upgrade, restore and URL changes wait for a plugin log line. [The readiness endpoint](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/main.py) checks startup completion and database connectivity. Test bounded polling, retaining rollback on failure. Review data ownership after user recreation and whether restore starts the service before its log directory exists. [PR 27](https://github.com/YunoHost-Apps/open-webui_ynh/pull/27) was closed without merging.
- **Configuration.** The comparison found 202 added environment reads, 7 removed names and 59 changed expression sets across the scanned backend. None of the removed names are in `conf/.env`. These include compatibility aliases, not necessarily new settings. [Configuration](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/config.py) now prefers `EMBEDDING_ENGINE` and falls back to `RAG_EMBEDDING_ENGINE`. Chunk size changed from 1000 to 1024 and retrieval top-k from 3 to 10. Verify persisted values. Upgrade does not regenerate `.env`. Check `ADMIN_EMAIL` and CORS after `change_url` because `mail` is derived at installation. [PR 26](https://github.com/YunoHost-Apps/open-webui_ynh/pull/26) reports the empty RAG choice cannot be submitted.
- **Identity and proxy.** [LDAP authentication](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/routers/auths.py) still supports anonymous lookup with an empty app DN. Check the permission filter, first-user admin assignment, denied users, MFA and browser refresh. Leave the new default email domain unset pending identity review. SSO is disabled in the manifest. The CLI now reads `FORWARDED_ALLOW_IPS`. Preserve the loopback value, verify the nginx forwarding chain and WebSocket upgrade, and check that the service port is inaccessible externally. The CLI defaults to a wildcard bind.
- **Attribution.** Compare the manifest's `BSD-3-Clause` label with the [release license](https://github.com/open-webui/open-webui/blob/v0.14.3/LICENSE) and [branding terms](https://docs.openwebui.com/license/) in a separate metadata review. Keep upstream branding and attribution intact.

## Disk and CPU experiment

The PyPI direct requirement comparison found 14 additions, 37 removals and 21 modifications including optional requirement metadata. Both Python 3.11 and 3.12 resolved on Linux x86-64 with builds disabled. The default resolution selected `torch==2.16.0` through sentence-transformers and accelerate, 15 NVIDIA libraries, three CUDA packages and Triton. A second resolution selected `torch==2.16.0+cpu` and omitted those 19 packages. These are resolver results, with no measured disk savings or runtime claims.

```bash
printf '%s\n' 'open-webui==0.14.3' > requirements.in
for py in 3.11 3.12; do
  uv pip compile requirements.in --no-build --python-version "$py" --python-platform x86_64-manylinux_2_36 -o "default-$py.txt"
  uv pip compile requirements.in --no-build --python-version "$py" --python-platform x86_64-manylinux_2_36 --torch-backend cpu -o "cpu-$py.txt"
done
```

Use a scratch directory. The stock package uses pip. Before proposing a CPU default, test a [PyTorch CPU wheel source](https://pytorch.org/get-started/locally/) scoped to the intended packages, architecture availability, local embeddings, upgrades with old CUDA libraries, and backup size. The service uses `PrivateDevices=yes` and `DevicePolicy=closed`. Optional GPU access requires separate device and security review. [Issue 21](https://github.com/YunoHost-Apps/open-webui_ynh/issues/21) explains the observed backup failures. The manifest currently advertises 10 GB of disk.

## Upstream maintenance

The README points to `testing`, the manifest lists DeMiro5001, and [PR 23](https://github.com/YunoHost-Apps/open-webui_ynh/pull/23) used a manifest-only bump. The [central updater](https://github.com/YunoHost/apps_tools/blob/main/autoupdate_app_sources/autoupdate_app_sources.py) filters catalog entries by working state and organization. The [May 11 rejection](https://github.com/YunoHost/apps/pull/3484) and the current [rejection list](https://github.com/YunoHost/apps/blob/main/rejectedlist.toml) explain why the package is outside that selection today. They do not establish the historical cause of every missed update. Preserve the [YunoHost source metadata](https://doc.yunohost.org/en/dev/packaging/resources/) and keep fork automation independent.
