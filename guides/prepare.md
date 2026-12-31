# Prepare a Reel

Writing or changing the script? Run `studio script <id>` before showing it. It checks the script against the project's own `script-rules.json` and lists what only a reader can judge. Fix every miss first.

1. **Keep the original.** `studio media add <recording> --role original --piece <id> --licence "recorded by the creator"`. The original is never changed, and the same file is never stored twice. If the transfer stops, run the same command.
   - From a phone: upload to a place this assistant can read, such as the project thread or an authorized media library, then add that file. Check that the service gives back the original and not a smaller copy.
   - Reusing an older edit? `studio library <words>` finds it. Add `--to <new folder>` to open it with its original layout. Check usage rights again first.
2. **Plan the edit.** Copy `templates/edit.json` to `edit.json` in the piece folder. Choose the strongest take, trim repeats and long gaps without clipping words, and set captions from what was actually said.
3. **Render.** `studio render <id>` makes the edit and the cover, then stores both. It handles cuts, titles, captions, sound level and a cover. Use `cover.y` to move the cover title off a face or product. Motion graphics, music mixing and speech-to-text need other tools. If you use one, store its project file with `--role bundle` and its result with `--role cut`.
4. **Write** the caption and any promised resource in `piece.md`. Put a comment or message automation under "Automation proposal". It is a separate decision.
5. **Watch it.** Check the first frame, cuts, caption timing, claims, sound, cover crop and last frame. The tool can't judge those.
6. **Package it.** `studio review <id>` freezes that exact version and lists checks that need attention, including missing permission for an asset.
7. **Record what the creator says** with `studio feedback` or `studio approve --scope edit`. The next change starts a new version. The reviewed one stays as it was.
8. `studio save`.

If rendering isn't possible here, save the plan, say which step wasn't done, and continue with research and writing.
