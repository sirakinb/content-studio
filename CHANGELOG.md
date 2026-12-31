# Changes

Updating the guide never touches your private records. Pull this repository, then run `./studio doctor`.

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
