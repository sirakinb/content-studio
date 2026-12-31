# Set up

About 20 minutes the first time. Steps 1 to 3 give you research, writing, drafts and reviews. Steps 4 and 5 add media and cloud editing. You can stop after any step.

Every command previews first. Nothing changes until you add `--apply`, and running it again is safe.

## 1. Get the guide

```
git clone https://github.com/sirakinb/content-studio
cd content-studio
./studio doctor
```

## 2. Create your private records

```
./studio setup --creator "Your name" --time-zone America/New_York
./studio setup --creator "Your name" --time-zone America/New_York --apply
```

This creates a `studio-records` folder next to the guide, with one fictional example. Cost: $0.

## 3. Connect a private repository

```
./studio setup --github YOUR-NAME/studio-records --create-remote          # preview
./studio setup --github YOUR-NAME/studio-records --create-remote --apply
cd ../studio-records && ../content-studio/studio save -m "First save"
```

Setup stops if the repository is public. "Missing or hidden" means it doesn't exist or this sign-in can't see it, so check which GitHub account you're using before creating anything.

The first save goes to a draft branch. When you're happy with it, run `studio accept --yes` to make it the agreed copy.

## 4. Connect private media storage

The tools use one private Cloudflare R2 bucket.

1. In the Cloudflare dashboard, open the account you want to use and check its account ID.
2. Create a bucket. Leave public access, the r2.dev address and custom domains off.
3. Under Manage API Tokens, create a token with **Object Read & Write**, limited to **that bucket only**, with an expiry date. Processes that only fetch media should use a separate **Object Read only** token.
4. Put the account ID and bucket name in `studio.json`. If you have another Cloudflare account that must never be used, add its ID to `forbidden_account_ids`.

```
"media": {"kind": "r2", "account_id": "...", "bucket": "...", "forbidden_account_ids": []}
```

5. Store the two token values where the work runs. Never put them in a file, a chat or a command you type.

| Where | How |
|---|---|
| Mac | Keychain Access: two items named `content-studio-r2`, with accounts `access_key_id` and `secret_access_key` |
| Claude cloud | The cloud environment's settings, as `STUDIO_R2_ACCESS_KEY_ID` and `STUDIO_R2_SECRET_ACCESS_KEY` |
| Codex cloud | The environment's settings, with the same two names. Codex removes values saved as secrets before the assistant starts work, so read [assistants.md](assistants.md) first |

Anyone who can use a cloud environment can read the values stored in it. That is why the token covers one bucket and expires.

6. Install the storage library with `python3 -m pip install -r tools/requirements.txt`, then run `./studio doctor`.
7. Add one harmless file and confirm that strangers are refused:

```
studio media add test.txt --role resource --licence "test"
studio media private a-...
```

## 5. Rendering

Install ffmpeg. Captions are typed or supplied. If a speech-to-text tool is installed, `studio doctor` lists it.

## 6. Choose a backup drive

See [backup-and-restore.md](backup-and-restore.md). This can wait.

## If something goes wrong

| Problem | Do this |
|---|---|
| Not sure what's connected | `./studio doctor` |
| Setup stopped halfway | Run the same command again. It does only what's left |
| Want to undo a fresh setup | `./studio setup --to ../studio-records --undo`, then add `--apply`. It refuses once there is real work or a cloud copy |
| A bad guide update | Run `git log --oneline` in the guide folder, then `git checkout` the commit before the update. Your records don't change |
| A bad edit to a record | Every save is kept. Ask for "the version before the last save", or use `git log` on that file |
