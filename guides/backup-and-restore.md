# Back up and restore

The drive is an independent copy. It can stay unplugged between backups. A disconnected drive receives nothing.

## Back up

1. Connect the drive. An encrypted drive is best for private material. The tools never format a drive.
2. Once: `studio drive choose /Volumes/YOUR-DRIVE`. It checks the drive, its encryption and its free space.
3. Whenever you like: `studio backup`.

Each run adds a dated snapshot with every branch of both repositories, all recorded media, and a list of exact versions, sizes and fingerprints. New media goes straight to the drive. Files already there aren't copied again. Nothing is ever removed from the drive, even if the cloud copy is deleted.

If the drive is missing, is a different drive, or is full, the backup pauses, tells you the date of the last good one, and creates nothing on your computer. If it stops halfway, run it again.

`studio drive status` shows the last verified backup.

**Not included:** passwords, keys, sign-ins, chats, and anything held only by another service. List other repositories or local tools you rely on under `backup` in `studio.json`.

## Restore

Preview first. It shows the source, date, space needed, missing items and destination.

```
studio restore --to ~/restored-studio                                          # everything, from the cloud
studio restore --to ~/restored-studio --project example                        # media for one project
studio restore --to ~/restored-studio --from /Volumes/YOUR-DRIVE               # latest snapshot, no internet needed
studio restore --to ~/restored-studio --from /Volumes/YOUR-DRIVE --snapshot 20260201T120000Z
```

Add `--apply` to do it. A one-project restore brings all text records, which are small, and only that project's media. It then opens a brief, an edit and its original as a test.

**If the cloud and your computer are both gone,** the guide itself is on the drive too. Use the newest file whose name starts with `content-studio-`:

```
git clone -b main /Volumes/YOUR-DRIVE/ContentStudioBackup/repos/content-studio-NEWEST.bundle content-studio
```

Restored copies keep publishing and schedules off. If you edit one and save, it goes to its own new branch, so it can't replace newer cloud work. Sign in to GitHub and storage again when you want to reconnect. Rebuilding a lost cloud account from a backup is a separate decision.
