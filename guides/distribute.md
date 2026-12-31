# Prepare distribution

This step prepares and checks. It doesn't publish.

1. Read pending and live posts from the publishing service, using read-only access. Save them as a private file: `{"checked_at": "...", "posts": [...]}`. It expires after 15 minutes. Remove signed media links before saving anything.
2. Run the preview:

```
studio release <id> --version 2 --account NAME --platform instagram --audience public --at 2026-02-01T17:00:00Z --live-check posts.json
```

3. Show the creator the whole preview: version, video, cover, caption, account, audience, time, automation and every stop.
4. The creator's approval must name that version and target. Record it with `studio approve --scope release`. A new edit, account, audience or time needs a new approval.
5. `--simulate` records a practice release. Running it twice does nothing the second time.
6. After a real release made in the publishing service, record it with `studio record-live`. If you aren't sure whether a post went out, look at the live account first. Never retry blindly.

## How a live path would work, if it's ever switched on

There is no code for it today. Adding it should require all of these: a separate credential that can only publish, a setting the creator turns on, an approval matching the exact version and target, a fresh check of live posts, a saved "in progress" mark before sending, the same key on every retry, and a read-back of the live link. It must refuse to run in a restored copy.
