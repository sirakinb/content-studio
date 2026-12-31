# Import existing work

For folders you already have on a computer. It copies. It never moves, renames or deletes your files.

1. Write a private plan that lists only the folders you mean. Keep it outside this public repository.

```
{"groups": [
  {"name": "first project notes", "root": "~/Projects/first", "include": ["*.md"], "exclude": ["drafts/*"], "to": "projects/first/notes"},
  {"name": "first project originals", "root": "~/Projects/first/video", "include": ["*.mov"], "to": "media:original", "licence": "recorded by the creator"}
]}
```

To link media to a piece, add `"piece": "demo-01"` to the group. Use the piece's id alone, and create the piece first.

2. `studio import plan.json` shows counts, sizes, duplicates, blocked files and a preview code. It copies nothing.
3. If that's right: `studio import plan.json --approve CODE`. It imports exactly what the preview showed. If any file changed, it stops and shows a new preview.
   For a large library, add `--unattended`. It asks nothing, waits out lost connections and a full disk, saves the records as it goes and ends with one summary. If the computer restarts, run the same command and it continues. Files that changed after the preview are left out and listed, unless you add `--if-changed current`.
4. `studio save`, then `studio media verify`.
5. To reopen an old edit later, `studio library <words>` finds its folder, and `studio library <name> --to <new folder>` puts it back together with its original names and layout, including files that several folders shared.

## Private folders

For client files, recordings with other people in them or footage that shows something sensitive, add `"private": true` to the group and send it to media storage, for example `"to": "media:original", "include": ["*"]`. Give the group a name that reveals nothing.

- Every file in it goes only to private storage, documents included. The records keep each file's size, fingerprint and a neutral name. The real names are in a list that is stored privately too.
- Run it with `--unattended`.
- `studio library` shows that the group exists. Opening it needs `studio library <name> --to <new folder> --private`. Assistants do that only when the creator asks for that folder by name, never while scouting or writing.
- Files that look like credentials are still blocked. The tool can't see a password that appears inside a video or picture.

It never follows links out of the folder you listed. It always skips key files, databases, sign-in files and session logs, and it blocks text that looks like a credential or a temporary link. Media streams straight to private storage, so it needs almost no free space.

Keep the originals until both the cloud copy and an SSD snapshot are verified and a test restore has worked.
