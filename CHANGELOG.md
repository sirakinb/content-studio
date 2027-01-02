# Changes

Updating the guide never touches your private records. Pull this repository, then run `./studio doctor`.

## 0.1.8

- `next` shows the creator's own topic list when nothing is in progress, instead of suggesting a scout. Save the numbered list inside the project's folder and name it in `project.md`, such as `topics: sources/topics.md`. Without that line, nothing changes.

## 0.1.7

- `playbook` prints the creator's named styles, rules and results from the newest saved copy. `resume`, `next`, `open` and `scout` point to it, and every script, brief or edit starts there.

## 0.1.6

- `script <id>` checks a script against your own rules, such as what the first sentence must name and where the ask goes. Rules live in your private records at `projects/<id>/script-rules.json`. `scout --check` applies them too, and `save --piece` tells you when a script misses one. Without that file, nothing changes.

## 0.1.5

- Import can now take private folders, such as client files or group calls. Names and text from them stay out of the records, and opening one needs `--private`.

## 0.1.4

- `library` finds older imported work and can put a folder back together, in the cloud or on a computer, with its original file names and layout.
- `resume`, `next` and `open` now find saved briefs, notes and records on a draft even when no piece changed.
- Import now notes where every repeated file came from, so a folder that shared files with another can be rebuilt completely. Run a new preview of an old plan and approve it to add those notes. Nothing is sent again.

## 0.1.3

- Import now copies text files byte for byte. Before, a file with Windows line endings was saved with its line endings changed and reported as not matching. Run a new preview of the same plan to put those copies right.

## 0.1.2

- `import --unattended` works through one approved preview without questions. It waits out lost connections, can be stopped and started, and ends with one summary.
- Two saves of the same draft that touched different files are now combined. Changes to the same piece are still kept as two drafts.
- A very slow connection now ends in a plain "not in the cloud yet" message instead of a technical error. Nothing was lost before this fix.

## 0.1.1

- `resume`, `next` and `open` now find a project by name, title or piece name when it's saved only on a draft, including from a brand new copy.

## 0.1.0

- First version of the `studio` tools: save and resume, private media, a small vertical edit, reviews, release previews, results, lessons, SSD backup, restore, import and setup.
- Clean starter records with one fictional example.
- Creator-specific rules moved out of the public guide and into private preferences.
