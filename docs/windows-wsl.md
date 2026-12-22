# Running kospex on Windows (WSL2)

kospex runs on Windows inside **WSL2** (Windows Subsystem for Linux), with no
changes: inside WSL it is an ordinary Linux install. It has been run this way
on an estate of around 1,000 repositories, using the default layout described
below.

Native Windows, without WSL, is not tested or supported.

> **The one rule.** Keep `~/kospex` and `~/code` inside the Linux filesystem,
> which is where `kospex init` puts them by default. Don't point `KOSPEX_HOME`
> or `KOSPEX_CODE` at `/mnt/c/...` or another Windows drive.

## Setting up

1. **Install WSL2 with Ubuntu 24.04.** From PowerShell: `wsl --install -d Ubuntu-24.04`.
   kospex needs Python 3.12 or later. Ubuntu 24.04 ships 3.12. Ubuntu 22.04 ships
   3.10, which `pip install kospex` will refuse; use a newer Python from
   [uv](https://docs.astral.sh/uv/) or pyenv if you have to stay on 22.04.
2. **Do everything from the WSL shell.** Install git, Python and kospex inside
   WSL, following [Getting started](getting-started) as for Linux. Don't mix a
   Windows Python or a Windows `scc.exe` with WSL paths.
3. **Install scc inside WSL.** kospex uses it for file types and complexity
   metrics. It's optional, but results are much better with it. The easiest
   way is [Homebrew](https://brew.sh), which runs on Linux and so in WSL:

   ```bash
   brew install scc
   ```

   Without Homebrew, download the Linux release from
   [boyter/scc](https://github.com/boyter/scc) and put `scc` on your `PATH`.
   Check with `scc --version`.
4. **Run `kospex init --create --verbose`** and keep the defaults: `~/kospex` and
   `~/code` in your WSL home.
5. **Clone with `kgit clone` from inside WSL**, rather than cloning with Git for
   Windows into a Windows folder.

To look at the clones from Windows, open `\\wsl$\Ubuntu-24.04\home\<you>\code` in
Explorer.

## Why not `/mnt/c`?

WSL reaches the Windows drives through a translation layer that is much slower than
the Linux filesystem and behaves differently:

- **Speed.** Syncing walks every file and runs `git log` and `scc` over each repo.
  On `/mnt/c` that can take several times as long, or more.
- **The database.** The Web UI, the CLI and `kospex-agent` use the SQLite database
  at the same time, and SQLite's file locking is unreliable on Windows drives.
  Expect `database is locked` errors.
- **The Web UI won't start.** kweb refuses to start if `kospex.auth.env` can be read
  by anyone but you. Files on Windows drives normally appear readable by everyone,
  and `chmod 600` doesn't change that, so a `KOSPEX_HOME` on `/mnt/c` will usually
  stop kweb. See [Web UI authentication](kweb/authentication).
- **Results.** A repo cloned with Git for Windows usually has Windows line endings
  (CRLF) in its files, so line counts can differ from a Linux clone of the same
  commit. Windows drives also ignore the case of file names.

## Git credentials

Git inside WSL doesn't use the credentials saved by Git for Windows. Pick one:

- The GitHub CLI, as in [Getting started](getting-started#using-the-github-cli-classic-tokens-and-saml):
  install `gh` inside WSL and run `gh auth setup-git`.
- SSH keys created inside WSL.
- Git Credential Manager from Git for Windows:

  ```bash
  git config --global credential.helper \
    "/mnt/c/Program Files/Git/mingw64/bin/git-credential-manager.exe"
  ```

If git reports `detected dubious ownership`, the same clone is being used by both
Git for Windows and git in WSL. Keep each clone on one side.

## The Web UI

Start `kweb` in the WSL shell and open
[http://localhost:8000](http://localhost:8000) in your Windows browser. WSL2 passes
`localhost` through to Windows, so nothing else is needed. The passphrase is printed
in the WSL terminal; see [Web UI authentication](kweb/authentication).

If `localhost` doesn't reach kweb (localhost forwarding is turned off, or you browse
to the WSL machine's IP address instead):

```bash
KOSPEX_WEB_ALLOWED_HOSTS=172.x.x.x kweb --host 0.0.0.0
```

`KOSPEX_WEB_ALLOWED_HOSTS` lists extra host names or IP addresses kweb answers to,
separated by commas, and can also go in [`kospex.env`](configuration). Without it,
a request to any host other than `localhost` or `127.0.0.1` gets `400 Invalid host
header`. Binding to `0.0.0.0` may make kweb reachable from other machines on your
network, depending on your WSL networking mode and firewall; it still asks for the
passphrase.

## Long and scheduled runs

WSL shuts a distribution down a while after you close its last terminal, which stops
anything running in it, including `kospex-agent` and cron jobs. For a one-off sync,
keep a terminal open. For scheduled runs, use Windows Task Scheduler to start the
command through WSL, which starts WSL when it needs to:

```
wsl.exe -d Ubuntu-24.04 -- bash -lc "kgit pull --all --no-prompt"
```

`--no-prompt` makes git fail instead of waiting for a password nobody will type.

## Disk space and memory

WSL2 stores the Linux filesystem in a virtual disk on your Windows drive. It grows as
you clone and sync, and doesn't shrink on its own when you delete files. A large
estate's clones and database can take tens of gigabytes, so check free space on that
drive. WSL2 also limits how much of the machine's memory Linux can use; to change
the limits, see Microsoft's
[WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config) page.
