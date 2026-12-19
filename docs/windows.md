# Running Kural on Windows

Local development only. You need **Docker Desktop** and **Git**. Nothing else: no `make`,
Python, Node or WSL terminal. The apps and the browser are built inside Docker.

> The script's logic is dry-run tested with a stand-in Docker, but it has not yet been run on a
> real Windows machine. If a step fails it prints the error, container status and recent logs:
> send that output.

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and
   [Git for Windows](https://git-scm.com/download/win). Open Docker Desktop and wait until
   it says it is running.
2. Open PowerShell and run:

```powershell
git clone https://github.com/santheesh73/Kural-version1.git
cd Kural-version1
powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1
```

The first run takes 5-15 minutes (it builds everything). It then prints the addresses:

- App: <http://localhost:5173>. Type **my bill**, or **submit a meter check request** to see
  the PIN and "yes" confirmation flow.
- Admin (skill review): <http://localhost:5174>.

Everything uses a fake practice electricity site and a fake voice; nothing real is contacted.

You can also double-click `scripts\windows\start.cmd` (and `stop.cmd`) in File Explorer.

Stop it, and start it again later:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1 -Down
powershell -ExecutionPolicy Bypass -File scripts\windows\start.ps1
```

## Upgrading from an earlier version

The database and Redis now use generated passwords instead of a fixed one. A database made by
an earlier version keeps its old password and will say `password authentication failed`. Run
this once (it deletes only the practice data, which the script recreates):

```powershell
docker compose down -v
```

Then run `scripts\windows\start.ps1` again.

The API now connects to the database as its own restricted login (`kural_api`) and cannot change
the schema or the audit log's protections; only the one-off migration step has the owner's
password, kept in `.env.postgres`. An older `.env.local` is updated automatically (the owner's
password moves to `.env.postgres`); an older database volume needs the `down -v` above.

## If something goes wrong
- **"Docker is not running":** open Docker Desktop and wait for it to start.
- **"port is already allocated":** something else uses 5173, 5174 or 8000; close it.
- **Very slow or out of memory:** Docker Desktop, Settings, Resources: give it 4 GB or more.
- **Cloned with an older copy and files look odd:** this repo forces LF line endings
  (`.gitattributes`); re-clone if a container fails with "bad interpreter" or a squid error.

The tests (`make test`, `make e2e`, `make eval`) still need the Linux tools: use WSL for those.
