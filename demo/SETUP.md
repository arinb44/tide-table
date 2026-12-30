# Refresh and publish the demo from a computer that is always on

Once a week the computer fetches new data, builds the page and pushes it to the branch `gh-pages`, which GitHub Pages
serves. It only makes outgoing connections: open no port on the router. Nothing runs until step 5.

It needs Linux, macOS, or Windows with WSL 2 (run every command inside Ubuntu), and git, Docker, [uv](https://docs.astral.sh/uv/)
and about 3 GB of disk. On a Mac, do not use Documents, Desktop or Downloads: scheduled jobs cannot read them.

## 1. A key for this repository only

On the always-on computer:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/tide-table -C "tide-table refresh"
cat ~/.ssh/tide-table.pub
```

The owner of the repository adds the printed line on GitHub under Settings, Deploy keys, Add deploy key, with
"Allow write access" on. The key can change every branch of this repository, and nothing else in the account.
Deleting it there ends the access at once. Never send the file without `.pub` to anyone.

## 2. The project

```bash
GIT_SSH_COMMAND="ssh -i ~/.ssh/tide-table -o IdentitiesOnly=yes" git clone git@github.com:arinb44/tide-table.git ~/tide-table
cd ~/tide-table
git config core.sshCommand "ssh -i ~/.ssh/tide-table -o IdentitiesOnly=yes"
cp .env.example .env
```

The first connection asks whether to trust github.com. Compare the fingerprint with
[GitHub's list](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints).
Choose a new `PGPASSWORD` in `.env` before going on.

## 3. The database and the first load

```bash
docker compose up -d --wait
docker update --restart unless-stopped $(docker compose ps -q postgres)
uv sync
uv run pipeline migrate
demo/refresh.sh
```

The second line brings the database back after a restart, if Docker itself starts with the computer. The last one takes
about 45 minutes the first time and publishes nothing.

## 4. Look at the page, then publish it once by hand

```bash
python3 -m http.server --directory output/site 8600 --bind 127.0.0.1
```

Open http://localhost:8600 and stop the server with Ctrl-C. If all is well:

```bash
demo/publish.sh
```

## 5. Switch the schedule on

Run `crontab -e` and add this line, for every Wednesday at 10:00:

```
0 10 * * 3 $HOME/tide-table/demo/refresh.sh --publish >> $HOME/tide-table/output/refresh.log 2>&1
```

Turn sleep off. On Windows, WSL must also be running at that time, with cron started in it.

## Later

- Did it work? Read the end of `output/refresh.log`, or the date on the page. Nobody is told when a run fails.
- Stop: remove the line from `crontab -e`. Also delete the deploy key if the computer should not publish any more.
- Take over changes to the code: `git pull && uv sync && uv run pipeline migrate`.
- Undo a bad page: `git revert` its commit on `gh-pages` and push.
