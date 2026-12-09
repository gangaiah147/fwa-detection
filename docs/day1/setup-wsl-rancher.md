# Day 1 setup: WSL + Rancher Desktop

Check with your security team first that the coding assistant may run in WSL and that MCP is allowed in your environment.

## 1. WSL (Ubuntu)

In PowerShell (admin):

```powershell
wsl --install -d Ubuntu-24.04
```

Reboot if asked, open Ubuntu, create your Linux user. Then:

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git make
python3 --version   # 3.11 or later
```

Keep the repo inside the Linux file system (for example `~/src/fwa-detection-poc`), not under `/mnt/c`. File access is much faster there.

## 2. Rancher Desktop

1. Install Rancher Desktop on Windows.
2. Preferences > WSL > Integrations: enable your Ubuntu distro.
3. Preferences > Container Engine: pick `dockerd (moby)` so `docker` commands work, or `containerd` and use `nerdctl`.
4. Kubernetes can stay off for this POC.

Check from Ubuntu:

```bash
docker version        # or: nerdctl version
docker run --rm hello-world
```

## 3. Git and GitHub

```bash
git config --global user.name "<your name>"
git config --global user.email "<your GitHub noreply email>"
gh auth login         # if the GitHub CLI is installed
git clone https://github.com/gangaiah147/fwa-detection-poc.git ~/src/fwa-detection-poc
```

## 4. Python environment and smoke test

```bash
cd ~/src/fwa-detection-poc
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
```

Expected: all smoke tests pass.

## 5. Coding assistant

- Claude Code: install in WSL, run `claude` in the repo root. Check that `/agents` lists `code-reviewer` and `test-writer`, and that `/specify`, `/plan`, `/tasks`, `/implement`, `/review` appear as commands.
- Copilot: open the repo in VS Code with the WSL extension. Use `.github/copilot-instructions.md` (to be mirrored from `CLAUDE.md`, task T204).

## 6. Day 1 done checklist

| Item | Done |
|---|---|
| WSL Ubuntu running, Python 3.11+ | |
| Rancher Desktop, `docker run hello-world` works from WSL | |
| Repo cloned inside WSL file system | |
| `python -m pytest -q` passes | |
| Assistant lists both agents and the five commands | |
| Read the constitution and AI usage rules | |
