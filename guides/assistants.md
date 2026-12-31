# Use it from Claude, Codex or T3 Code

Say **"Resume Content Studio"**. To keep your work, say **"Save this"**. The rest is the assistant's job.

## Is it really saved?

- **Saved to the cloud and checked**: the assistant read the cloud copy back and it matched.
- **NOT in the cloud yet**: it's only on that machine. Ask it to save again before you leave.
- **There are now two drafts**: something else saved first. Both are kept. Ask to see both, then choose.

If an assistant says "saved" without one of these lines, ask it to run `studio save` and show the result.

## What to connect

| | Claude Projects (cloud) | Codex cloud | Claude Code, Codex or T3 Code on a computer |
|---|---|---|---|
| Repositories | Add `content-studio` and `studio-records` to the project | Create an environment for `studio-records`. Its setup script clones the public guide next to it | Clone both into one folder |
| Reads the latest work | Each new thread gets a fresh copy, and `resume` checks again | Same | `resume` checks each time |
| Saves | To its own branch. `resume` finds drafts on any branch | Usually by opening a pull request, which `resume` also finds | To a draft branch |
| Media key | In the cloud environment's settings | See the note below | In the Mac Keychain |
| Runs with your computer off | Yes | Yes | No. T3 Code runs assistants on the computer that hosts it |
| Schedules | Yes, as scheduled tasks in the project | Not set up here | Only while the computer is awake |

**Project instructions to paste into Claude or Codex:**

> For content work, open the studio-records repository and follow its AGENTS.md. Start with "studio resume". Save at checkpoints and tell me exactly what the save command reported. Never publish, message anyone or change a schedule.

**Codex cloud and media.** Codex removes secrets before the assistant starts, and its internet access is off by default. For words and reviews, nothing extra is needed beyond access to GitHub. For media, either fetch the files in the setup script, or allow the storage address and use an environment variable with a read-only key. An environment variable can be read by the assistant, so prefer the setup script.

**A tool that can only read** can still help. Ask it for the exact new wording, then have a tool that can save put it in the record.

## Refresh

Start a new thread, or say "Check the cloud for newer drafts". Uploaded copies of files don't refresh, so don't use them for current work.

## Two-minute handoff check

1. In Claude: "In the example project, change the last sentence of demo-01 and save it."
2. In Codex or T3 Code, in a new session: "Resume the example project." It should find that draft without any other help.
3. There: "Change one more sentence and save it."
4. In a new Claude thread: "Resume the example project." The exact sentence from step 3 should be there.

It passes only if nobody pasted anything.
