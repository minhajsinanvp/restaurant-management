# MeelMate CI/CD — plan & setup

**Status (2026-10-03):** Pipeline files are in the repo. **GitLab Runner on the droplet is deferred** (SSH/internet too slow for a reliable install session). Use the checklist below when you are ready.

```text
laptop: git push origin v2/foundation
        └─ GitLab job open_mr_to_staging  →  MR into staging (you merge)
                                                    │
                                                    ▼
                              merge to staging (manual)
                                                    │
                                                    ▼
                         GitLab job deploy_staging (runner tag: meelmate)
                                                    │
                                                    ▼
                    /home/meelmate/code → pull staging → rebuild api+web
```

Repo files:

- `.gitlab-ci.yml`
- `scripts/ci/open_mr_to_staging.py` (+ `.sh` helper)
- `scripts/ci/deploy_staging.sh`: prod compose deploy with pre-deploy backup, migrate gate,
  smoke test and rollback via `DEPLOY_REF=<sha>`. See [`docs/v2/OPS.md`](../OPS.md) §4.
- `server_restart.sh` / `backend_restart.sh` / `frontend_restart.sh`: dev compose only. They
  refuse to run on a host with `.env.prod`.

Until the runner is online, deploy manually on the droplet:

```bash
cd /home/meelmate/code
scripts/ci/deploy_staging.sh          # fetches origin/staging itself
```

---

## Deferred setup checklist (do when SSH is usable)

Work **on the droplet as root** (`ssh meelmate`). Cursor agents cannot.

### A — Project Access Token (auto MR) — can do from laptop anytime

1. GitLab → project **meelmate** → **Settings → Access tokens**
2. Create **Project Access Token**
   - Name: `ci-mr-bot`
   - Role: Developer (or Maintainer)
   - Scopes: **`api`**
3. **Settings → CI/CD → Variables** → Add:
   - Key: `GITLAB_TOKEN`
   - Value: that token
   - Masked: yes
   - Protected: **off** (so `v2/foundation` pipelines can see it)

Without `GITLAB_TOKEN`, open an MR manually:

```bash
git push origin HEAD:v2/foundation \
  -o merge_request.create \
  -o merge_request.target=staging \
  -o merge_request.title="Release: v2/foundation → staging" \
  -o merge_request.assign=minhajsinanvp
```

CI `open_mr_to_staging` assigns **`minhajsinanvp`** by default (`GITLAB_MR_ASSIGNEE`, email `minhajsinanvp@gmail.com`) so you get the merge notification.

### B — Where to get the **runner token** (GitLab UI)

1. Open https://gitlab.com/minhajsinan/meelmate  
2. **Settings → CI/CD** → expand **Runners**  
3. **New project runner**
   - Tags: `meelmate`
   - Untick **Run untagged jobs**
   - Platform: Linux
4. **Create runner**
5. Copy the token — it looks like **`glrt-...`** (shown once)

That `glrt-` token is **only** for `gitlab-runner register`. It is **not** the same as `GITLAB_TOKEN` (MR bot).

If you already created a runner but lost the token: delete it in the UI and create a new one.

### C — Install + register runner on droplet

```bash
ssh meelmate

# 1) Install
curl -L https://packages.gitlab.com/install/repositories/runner/gitlab-runner/script.deb.sh | bash
apt-get install -y gitlab-runner

# 2) Register (paste glrt- token from step B)
gitlab-runner register \
  --non-interactive \
  --url "https://gitlab.com/" \
  --token "glrt-PASTE_HERE" \
  --executor "shell" \
  --description "meelmate-droplet" \
  --tag-list "meelmate" \
  --run-untagged="false"

# If you already started an interactive register, finish with:
#   executor = shell
#   tags     = meelmate
#   untagged = false

# 3) Start
systemctl enable --now gitlab-runner
gitlab-runner list
gitlab-runner verify
systemctl status gitlab-runner --no-pager
```

In GitLab → **Runners**, the runner should show **online** with tag `meelmate`.

### D — Permissions so deploy can touch Docker + code

Live app path: **`/home/meelmate/code`** (branch `staging`). Linux user **`meelmate`** must exist (home may already be there as a folder).

```bash
# Create user if missing, own the tree, docker + git + SSH (deploy key)
id meelmate >/dev/null 2>&1 || useradd -d /home/meelmate -s /bin/bash meelmate
chown -R meelmate:meelmate /home/meelmate
usermod -aG docker meelmate
sudo -u meelmate git config --global user.email "ci@meelmate.local"
sudo -u meelmate git config --global user.name "MeelMate CI"
git config --system --add safe.directory /home/meelmate/code

# Runner service must use --user meelmate (config.toml user= is ignored if systemd forces gitlab-runner)
gitlab-runner uninstall
gitlab-runner install --user=meelmate --working-directory=/home/meelmate
systemctl daemon-reload
systemctl enable --now gitlab-runner

# SSH: copy root's gitlab_meelmate key into ~meelmate/.ssh (origin is git@gitlab.com:…)
# Caddy reload from CI:
echo 'meelmate ALL=(root) NOPASSWD: /usr/bin/systemctl reload caddy' > /etc/sudoers.d/meelmate-caddy
chmod 440 /etc/sudoers.d/meelmate-caddy
visudo -cf /etc/sudoers.d/meelmate-caddy
```

Check git remote + secrets (never commit these):

```bash
cd /home/meelmate/code
git remote -v    # origin → gitlab.com:minhajsinan/meelmate.git
git branch       # should be able to use staging
test -f backend/config/local_settings.py && echo "local_settings OK"
```

### E — First real pipeline

1. Commit + push CI files on `v2/foundation` (if not already on GitLab)
2. CI opens MR → `staging` (or open manually — see A)
3. **You merge** the MR in GitLab
4. Job `deploy_staging` runs on the droplet runner → rebuilds api + web

If the runner is still offline, merge still works; deploy just won’t run until C–D are done.

---

## Daily workflow (after runner is online)

```bash
# laptop, on v2/foundation
git push origin v2/foundation
# → CI opens/reuses MR into staging

# GitLab: Merge MR into staging
# → deploy_staging on droplet
```

Manual deploy (always works):

```bash
ssh meelmate
cd /home/meelmate/code
bash scripts/ci/deploy_staging.sh
# or: ./server_restart.sh
```

---

## Branch rules

| Branch | Protect | Who merges |
|--------|---------|------------|
| `staging` | yes | you (Maintainer) — **manual merge only** |
| `v2/foundation` | optional | push OK |

Do **not** turn on auto-merge for this flow.

---

## Resume note

If register was started but not finished (`gitlab-runner register --url https://gitlab.com --token glrt-…`):

1. Run `gitlab-runner list` — if empty, register again with the full non-interactive command in **C** (new `glrt-` token if the old one was consumed).
2. Then continue **D** → **E**.

SSH to this droplet is often high-latency from India (~200 ms+); prefer one-shot commands or wait for a better connection before doing C–D.
