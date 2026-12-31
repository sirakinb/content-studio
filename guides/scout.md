# Scout today

1. Run `studio scout <project>`. For the scheduled brief use `--morning`, which makes one per day and starts at 8:00 a.m. in the creator's time zone. A manual brief never replaces or blocks it.
2. The new file lists what you must read: the last seven briefs, recent results, one lesson, the latest trend scan and scorecard. If one is stale or missing, say so in the brief.
3. Research several sources. Start with the original announcement or a working demo, then relevant posts and repositories. A repost isn't confirmation. Say when you couldn't open the footage. Paid research stays off unless `studio.json` allows it.
4. Rank **three** ideas by what the viewer gains, how clearly the proof can be shown, timing, and a reason to save or share. Drop an idea if its best proof only supports a weaker claim.
5. Write **one** spoken script for the winner. It should be easy to read aloud, with no links, labels or source notes.
6. Fill in the opening shot and the first six seconds. They should work with the sound on and off.
7. Say how the earlier lesson changed this brief, or why it doesn't apply. Change one thing at a time.
8. Put every claim, link and date checked in the matching `.sources.md` file.
9. If the project has a `script-rules.json`, the next check applies it to the script. A script that misses a rule isn't ready to show.
10. Run `studio scout <project> --check <file>`, fix what it lists, then `studio save`.

When the creator picks the idea, run `studio piece <brief> <piece-id>`.
