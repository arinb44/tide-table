# Host the demo on a computer that is always on

There are two ways. Both fetch new data once a week, and need no open port on the router.

- **With Docker**, the computer serves the page itself, and a Cloudflare Tunnel makes it public. No access to GitHub is needed.
- **With GitHub Pages**, the computer only builds the page and pushes it. The page stays up when the computer is off.

## With Docker

It needs git, Docker and about 4 GB of disk.

```bash
git clone https://github.com/arinb44/tide-table.git
cd tide-table
cp .env.example .env
```

Choose a new `PGPASSWORD` in `.env` now: the database keeps the one it first starts with. Then:

```bash
docker compose --profile site up -d --build --wait
docker compose logs -f refresh
```

The first load takes about 45 minutes, and until then the page answers "not found". Ctrl-C leaves the log, not the job.
When it says `built output/site`, open http://localhost:8600. `SITE_PORT` in `.env` changes the port.

Then point the tunnel's public hostname at the page and at nothing else:

- `cloudflared` runs directly on the computer: `http://localhost:8600`
- `cloudflared` runs in Docker: attach its container to the network `stock-pipeline_web` and use `http://web:8080`

Never give the tunnel Postgres or the full dashboard: neither is meant for the public, and the sources' terms do not
allow showing all of their data.

- All of it starts again with Docker. Let Docker start with the computer, and turn sleep off.
- Did it work? See `docker compose logs refresh`, or the date on the page. Nobody is told when a run fails.
- Take over changes to the code: `git pull`, then the `up` command again. The page itself is renewed at the next weekly run,
  or at once with `docker compose exec refresh demo/refresh.sh`.
- Stop: `docker compose --profile site down`. Do not add `-v`: that deletes the data.

## With GitHub Pages

It needs Linux, macOS, or Windows with WSL 2 (run every command inside Ubuntu), and git, Docker, [uv](https://docs.astral.sh/uv/)
and about 3 GB of disk. On a Mac, do not use Documents, Desktop or Downloads: scheduled jobs cannot read them. Nothing runs
until step 5.

### 1. A key for this repository only

On the always-on computer:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/tide-table -C "tide-table refresh"
cat ~/.ssh/tide-table.pub
```

The owner of the repository adds the printed line on GitHub under Settings, Deploy keys, Add deploy key, with
"Allow write access" on. The key can change every branch of this repository, and nothing else in the account.
Deleting it there ends the access at once. Never send the file without `.pub` to anyone.

### 2. The project

```bash
GIT_SSH_COMMAND="ssh -i ~/.ssh/tide-table -o IdentitiesOnly=yes" git clone git@github.com:arinb44/tide-table.git ~/tide-table
cd ~/tide-table
git config core.sshCommand "ssh -i ~/.ssh/tide-table -o IdentitiesOnly=yes"
cp .env.example .env
```

The first connection asks whether to trust github.com. Compare the fingerprint with
[GitHub's list](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints).
Choose a new `PGPASSWORD` in `.env` before going on.

### 3. The database and the first load

```bash
docker compose up -d --wait
uv sync
uv run pipeline migrate
demo/refresh.sh
```

The last one takes about 45 minutes the first time and publishes nothing. The database comes back after a restart, if
Docker itself starts with the computer.

### 4. Look at the page, then publish it once by hand

```bash
python3 -m http.server --directory output/site 8600 --bind 127.0.0.1
```

Open http://localhost:8600 and stop the server with Ctrl-C. If all is well:

```bash
demo/publish.sh
```

### 5. Switch the schedule on

Run `crontab -e` and add this line, for every Wednesday at 10:00:

```
0 10 * * 3 $HOME/tide-table/demo/refresh.sh --publish >> $HOME/tide-table/output/refresh.log 2>&1
```

Turn sleep off. On Windows, WSL must also be running at that time, with cron started in it.

### Later

- Did it work? Read the end of `output/refresh.log`, or the date on the page. Nobody is told when a run fails.
- Stop: remove the line from `crontab -e`. Also delete the deploy key if the computer should not publish any more.
- Take over changes to the code: `git pull && uv sync && uv run pipeline migrate`.
- Undo a bad page: `git revert` its commit on `gh-pages` and push.
