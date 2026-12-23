# Changelog

<img src="../assets/logo-senv-transparent.png" alt="" height="90" align="right">

Changes since the December 16 build (`b547a68`).

## Proxy connections in parallel sessions

Px 0.13.2 keeps HTTPS tunnels open without occupying one thread per tunnel.
For example, to upgrade while several terminals are open, run `up pxs`.
After active transfers finish, run `pxkill && px && ensure_internet.bat`.
A restart now stops if TCP port 3128 is still busy five seconds after shutdown begins.
[Proxy upgrade instructions](../how-to/work-behind-a-corporate-proxy.md#upgrade-px-on-a-team-share)
cover publication and existing settings.

## HTTPS during onboarding

`getstarted.bat` now uses Windows curl to verify certificates for both
release lookups and downloads. If verification fails, the script returns
code 5 before installation. Corporate HTTPS inspection requires the
approved CA in the Windows trust store.

## Building profiles

`adm\build_all.bat` now builds profiles such as `team` and `team_test` once
each and reports a failure if any profile fails. Set `SENV_PUBLISH_UNC=1`
in an unattended build shell to publish directly to the configured shares.
The `pb` and `ba` aliases report inaccessible shares. The build verifies
that the remote executable matches the local copy before updating `version`.

## GitHub CLI discovery

The GitHub CLI wrappers now find `gh.exe` under `ghs\current` in both ZIP
and system installations. For example, `ghclear` checks the `bin` directory
and then the root of `current` before searching the command path.
