# Private studio records

These are {{creator}}'s private working records. The public guide and tools live at {{guide}}. If that folder isn't next to this one, clone it there first.

1. **Start** by running `../content-studio/studio resume`, or `resume <project>`. It checks every saved draft, whatever its branch is called. If you can't run commands, read [index.md](index.md), then the project's `current.md`, then look for newer branches and draft pull requests that change the same piece.
   To answer a question, stay read-only: `resume` and `next <project>` never switch drafts. Below, `studio` means `../content-studio/studio`.
2. **Before editing**, run `studio open <project>`. If it reports two drafts, show both and ask which to continue. Never pick one silently.
3. **Before any script, brief or edit**, run `studio playbook` if this folder has a playbook. It holds the named styles, rules and results. To start one, copy [templates/playbook.md](templates/playbook.md) to `playbook.md`.
   **Then read** [preferences.md](preferences.md), the project's `project.md` and at most three relevant lessons. Load nothing else until the task needs it.
4. **Edit** `piece.md` and `edit.json`. Don't edit `index.md`, `current.md`, `versions/` or anything already in `approvals.jsonl`, `receipts.jsonl` or `results.jsonl`.
5. **Save** at each real checkpoint with `studio save -m "what changed" --piece <id> --decision "..." --uncertain "..." --next "..."`. Only say it's saved when the command says "Saved to the cloud and checked". Otherwise say it's pending and why.
6. **A saved draft is not an approval.** Record approvals only from the creator's own words, for one version and one scope. Approving an edit never permits a release.
7. **Never** publish, message anyone, switch on an automation, change a schedule, spend money or delete media from these records.
8. **Never** save passwords, keys, signed links, messages or details about individual people here.

Follow the guide's `Workflow.md` for the work itself. Keep one project's voice, offers, approvals and results out of another.
