# Installing PicoChess on Windows

The Windows installer prepares PicoChess and can install official Stockfish
and Lc0 for AMD64. It does not install Windows services, scheduled tasks, drivers, firewall
rules, or Linux host integrations. It can use an existing repository checkout
or clone the repository when the selected installation directory is absent or
empty.

The supported Python range is CPython 3.11 through 3.15 for x64/AMD64. The
currently validated baseline is CPython 3.15.3 on 64-bit Windows. A current
patch release is recommended: 3.11.18, 3.12.16, 3.13.18, 3.14.10 and 3.15.2
add the `ssl` denylist of known compromised certificates described in
[CVE-2026-115557](https://nvd.nist.gov/vuln/detail/cve-2026-115557). Debian
treats this as security feature work rather than a vulnerability, so Raspberry
Pi and Debian Trixie installations keep running the system Python 3.13.5.

## Prerequisites

- 64-bit Windows 10 or Windows 11.
- CPython 3.11, 3.12, 3.13, 3.14, or 3.15 from
  <https://www.python.org/downloads/windows/>. Select **Windows installer
  (64-bit)** for x64/AMD64, not **Windows installer (ARM64)**. Although both
  builds are 64-bit, the current Windows dependencies do not support ARM64.
  Enabling the Python launcher (`py.exe`) during installation is recommended.
- Git for Windows when the repository still needs to be cloned, or when using
  the optional repository-update mode.
- Internet access for Python dependencies and selected resource packs.

The installer does not require administrator privileges. Do not install
PicoChess under `Program Files`; a normal user-writable directory is preferred.

## Basic installation

From an existing PicoChess checkout, open PowerShell in the repository root:

```powershell
.\install-picochess-windows.ps1
```

When PowerShell script execution is restricted, enable it only for the current
PowerShell process and then run the installer:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\install-picochess-windows.ps1
```

To use the script as a bootstrap installer outside a checkout:

```powershell
.\install-picochess-windows.ps1 -InstallDir "$env:USERPROFILE\PicoChess"
```

The installer creates or reuses `venv`, installs `requirements.txt`, creates
runtime directories and `talker\voices\voices.ini`, installs portable resource
packs, and runs dependency/import smoke tests.

It never resets local Git changes. Repository updating is opt-in and succeeds
only on a clean branch using a fast-forward-only pull:

```powershell
.\install-picochess-windows.ps1 -UpdateRepo
```

## Resource selection

The default resource selection is:

```text
Engines, Lc0, Books, OpeningData, Games
```

Select a subset or skip all resource downloads with:

```powershell
.\install-picochess-windows.ps1 -Resources Books,OpeningData
.\install-picochess-windows.ps1 -SkipResources
```

Existing resources with their expected marker files are preserved. Incomplete
resource directories cause the installer to stop rather than merge unknown
content. `-ForceResources` moves existing data to a timestamped backup under
`%LOCALAPPDATA%\PicoChess\backups` before installing a clean copy.

### Games database limitation

The games resource pack supplies database data, but the web client's Games tab
also needs a `tcscid` HTTP server on port 7778. The resource pack contains
Linux/Raspberry Pi binaries, so the Windows installer does not install Scid.

To try the Games tab on Windows, install the 64-bit Windows version of
[Scid vs. PC](https://scidvspc.sourceforge.net/) yourself. Then start PicoChess
with the optional launcher:

```powershell
.\start-picochess-windows.ps1
```

The launcher searches for `tcscid.exe` in `PICOCHESS_TCSCID`, `PATH`, and common
Scid vs. PC installation directories. An explicit path can also be supplied:

```powershell
.\start-picochess-windows.ps1 -TcscidPath "C:\Program Files\Scid vs PC-4.27\bin\tcscid.exe"
```

Scid vs. PC 4.27 currently bundles Tcl 8.5 on Windows, while the downloaded
games resource uses a Wapp script written for Tcl 8.6. The launcher applies the
small Tcl 8.5 compatibility update to that resource automatically.

When `tcscid.exe` and the games data are available, the launcher runs
`tcscid.exe get_games.tcl --server 7778`, waits for the port, starts PicoChess,
and stops only the helper process it created when PicoChess exits. If Scid is
missing or fails to start, PicoChess still starts normally and only the Games
tab lacks database results. No Windows service is installed.

### MAME limitation

The existing MAME resource packs are distributed by the Linux engine installer
and include platform-specific runtime assumptions. They are not installed on
Windows. Windows MAME support needs a native resource pack and runtime validation
before it can safely become an installer option.

## Engines and configuration

The default resource selection downloads the official
[Stockfish 19 Windows x86-64 universal build](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19)
and keeps its upstream file name. A separate PicoChess v4.4.1 metadata archive
supplies only `engines.ini` and the Elo levels in
`stockfish-windows-x86-64-universal.exe.uci`. Both downloads have pinned
SHA-256 checksums, and Stockfish must answer the UCI handshake before anything
is installed under:

```text
engines\AMD64\
```

An existing `engines\AMD64` directory is kept. If it does not contain the
official Stockfish file, for example an earlier installation with
`a-stockf.exe`, the installer warns and leaves it unchanged. Rerun with
`-ForceResources` to back it up and install official Stockfish.

The installer always preserves an existing `picochess.ini`. If it is missing,
the installer copies `picochess.ini.example-web-AMD64` to `picochess.ini`. That
example uses `engines\AMD64\stockfish-windows-x86-64-universal.exe` as both the
playing engine and `tutor-engine`, and is set up for web-only use. An earlier
`picochess.ini` that names `a-stockf.exe` must be updated by hand after
switching to the official Stockfish file.

### Lc0

The `Lc0` resource installs the official
[Lc0 v0.32.1 CPU build with OpenBLAS](https://github.com/LeelaChessZero/lc0/releases/tag/v0.32.1)
next to Stockfish in `engines\AMD64`. It adds the same catalog entries as
Linux: `lc0.exe`, `classic.exe`, `elitev2.exe`, `maiav0321.exe` and
`maia3.exe`. The extra entries are copies of `lc0.exe`, each with its own
levels file from a PicoChess v4.4.1 metadata archive. When
`engines\lc0_weights` is missing, the installer also downloads the shared
`lc0_weights.tar.gz` (about 620 MB) and points the levels files at it. An
existing weights folder is reused as it is.

All downloads have pinned SHA-256 checksums. Before installing, each entry
must complete a short search with its network. Lc0 is added to an existing
`engines\AMD64` without changing Stockfish, and its catalog sections are
appended after the existing ones. If the Lc0 step fails, the installer warns
and continues; Stockfish remains usable. To install or retry only Lc0:

```powershell
.\install-picochess-windows.ps1 -Resources Lc0
```

To use an NVIDIA graphics card instead of OpenBLAS, see the
[Windows and macOS Lc0 section](../update-engine-resources.md#windows-and-macos-lc0)
of the engine update guide.

To add an engine you already have, such as Fritz or another commercial UCI
engine, next to Stockfish, see
[Adding your own UCI engine](../add-own-engine.md). The guide includes a
prompt for an AI coding assistant.

To install the other resource packs without the engine, pass an explicit list:

```powershell
.\install-picochess-windows.ps1 -Resources Books,OpeningData,Games
```

## Validation and recovery options

Inspect prerequisites and an existing checkout without changing anything:

```powershell
.\install-picochess-windows.ps1 -ValidateOnly
```

Other recovery and diagnostic switches are:

```powershell
# Move the current venv aside and build a new one.
.\install-picochess-windows.ps1 -RecreateVenv

# Install without running the final imports and --help checks.
.\install-picochess-windows.ps1 -SkipSmokeTests
```

The old environment created by `-RecreateVenv` is retained as
`venv.backup.<timestamp>` until it is removed manually.

## Starting PicoChess

After installing and configuring a Windows engine, run from the repository root:

```powershell
.\start-picochess-windows.ps1
```

To bypass Scid discovery explicitly, use:

```powershell
.\start-picochess-windows.ps1 -SkipGamesServer
```

Then open <http://localhost:8080>. See
[Windows port status](windows-port-status.md) for currently validated features
and known Windows limitations.
