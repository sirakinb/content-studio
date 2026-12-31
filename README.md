# Content Studio

A small, file-based studio for one creator and any assistant. Ask for what you want in plain words. Your ideas, drafts, approvals and results live in your own private repository, your media lives in your own private storage, and this public guide holds only the method and the tools.

## What to ask for

| Ask | What happens |
|---|---|
| "Resume Content Studio." | Finds your latest saved draft, wherever it was saved, and tells you the next step |
| "Scout today." | Three ranked ideas, one spoken script, an opening shot and a plan for the first six seconds |
| "Here's my recording. Prepare it." | Keeps the original, makes an edit and cover, and packages one version for review |
| "Prepare distribution." | Shows exactly what would go out and every reason to stop. It doesn't publish |
| "Review performance." | Records results with their age and audience, and picks one thing to test next |
| "Back up Content Studio to my SSD." | Adds a dated, verified snapshot to a drive you chose |
| "Restore Content Studio locally." | Previews, then rebuilds one project or everything in a new folder |

## Start here

- Setting up for the first time: [guides/setup.md](guides/setup.md)
- Using Claude, Codex or T3 Code: [guides/assistants.md](guides/assistants.md)
- Backing up and restoring: [guides/backup-and-restore.md](guides/backup-and-restore.md)
- How the work gets done: [Workflow.md](Workflow.md)
- For assistants: [AGENTS.md](AGENTS.md)

## Try it without connecting anything

You need Git and Python 3.9 or newer. Rendering also needs ffmpeg.

```
git clone https://github.com/sirakinb/content-studio
cd content-studio
./studio setup --creator "Your name" --time-zone America/New_York          # preview only
./studio setup --creator "Your name" --time-zone America/New_York --apply  # creates ../studio-records
./studio next example
```

The example is fictional. Run the tests with `python3 -m pytest tests`.

## What it never does

It has no code that publishes, messages people, switches on an automation or deletes stored media. A saved draft is never treated as an approval, and approving an edit is never treated as permission to release it.
