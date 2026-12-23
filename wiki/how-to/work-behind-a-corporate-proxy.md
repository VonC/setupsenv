# How to work behind a corporate proxy

<img src="../assets/logo-senv-envvars-transparent.png" alt="" height="90" align="right">

Goal: give every senv session (curl, git, package managers) internet access
through an authenticating corporate proxy, without storing credentials.

senv uses [px](https://github.com/genotrance/px), a local proxy that handles
the corporate authentication (NTLM/Kerberos) and listens on `127.0.0.1`.
Sessions then point at that local port.

## 📋 Steps

1. Add `px` to the profile application list (`custom\install_<profile>.list`):

   ```text
   px-* pxs
   ```

2. Configure the upstream in `custom\px.ini` (placeholders, use your real
   corporate values in the private repository only):

   ```ini
   [proxy]
   server = proxy.example.corp:8080
   port = 3128
   listen = 127.0.0.1
   ```

3. Point the sessions at the local proxy in `custom\senv.custom.bat`:

   ```bat
   set "HTTP_PROXY=http://127.0.0.1:3128"
   set "HTTPS_PROXY=http://127.0.0.1:3128"
   set "NO_PROXY=localhost,127.0.0.1,.example.corp"
   ```

   `setup.bat` treats a missing `HTTP_PROXY`/`HTTPS_PROXY` in that file as a
   fatal error once `senv.custom.bat` exists.

4. Start it: the install hook `custom\pxs.post.bat` copies `px.ini` into
   `%HOME%` and launches px. After that, each session inherits the proxy
   variables from `senv.custom.bat`.

## Upgrade Px on a team share

Publish the Windows x64 archive separately from the profile build. For
example, place the verified ZIP in `%PRGS%\setup` and run the following
commands from the maintainer checkout.

```cmd
lsenv
pb px-v0.13.2-windows-amd64.zip all
ba
```

Check that the intended ZIP is last in `dir /OD /B px-*` in each profile
setup directory. Setup selects the most recently modified matching file.

On a client, run `up pxs` for a targeted update. Check the upstream in
`%HOME%\px.ini` after the profile's install hook runs. A running proxy keeps
its old code and settings until it restarts. The quick `upg` command only
refreshes Git and the senv scripts.

After active transfers finish, run the following command in CMD.

```cmd
pxkill && px && ensure_internet.bat
```

`pxkill` waits up to five seconds for the launcher to exit and for TCP
port 3128 to have no listeners. If the port stays busy, the restart stops.
Use PowerShell to identify the owner before retrying.

```powershell
Get-NetTCPConnection -LocalPort 3128 -State Listen |
    ForEach-Object { Get-Process -Id $_.OwningProcess } |
    Select-Object Id, ProcessName, Path
```

The listener can be a Python child of Px. Check the executable path before
stopping any process. `pxkill` never terminates a process based on port
ownership alone.

Px 0.13.2 relays established CONNECT tunnels asynchronously. Its defaults
of one worker and 32 threads allow many terminals to share the proxy.

## Daily use

- `ti` (testinternet): checks connectivity with the portable `curl` against
  a rotating test URL,
- `ei` (ensure_internet): runs `ti`; when offline and `HTTPS_PROXY` is set,
  it restarts the local proxy (`pxkill.bat` then `px.bat`, both shipped in
  senv `bin\` and copied to `%HOME%\bin` at setup) and re-tests.

Scripts that need the network (`dwl`, `gsh`) call `ei` themselves.

A working proxy can still refuse a whole category of sites with
`403 Forbidden` and an HTML page of its own. Container registries are a
common one, which stops the tools that download from them, such as Trivy
and its vulnerability database (Grype is the fallback): see
[scan a project's dependencies](scan-dependencies-for-vulnerabilities.md#behind-a-proxy-that-blocks-container-registries).

## ✅ Check

`ti` reports success, and `curl -I https://github.com` answers from a senv
session while the proxy variables are set.

Related: [commands](../reference/commands.md),
[custom repository](../../custom_example/README.md).
