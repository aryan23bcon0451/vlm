# SeedGround

Build small, trusted image-text grounding datasets for training vision-language models to inspect agricultural seeds.

## Run

Double-click `start.cmd`, or run `.\start.cmd`, then open http://localhost:8765.

The first run on a new computer needs Python 3.12+, Node 22+ and internet access to install packages.

## Workflow

1. **Datasets**: create one per crop, adjust its seed classes, and import images one seed lot at a time. Exact duplicates and damaged files are skipped.
2. **Annotate**: click **Detect seeds** or draw around each seed, give each one a class, then click **Write standard texts** and add your own. Work saves automatically.
3. **Review**: approve (A), reject with a reason (R) or edit (E).
4. **Export**: package the Gold samples as a versioned zip.

Annotation keys: 1-9 and 0 set the class, V select, B box, P polygon, O point, H move view, Space + drag to pan, scroll to zoom,
Shift + click to select several, Delete, Ctrl+Z, Ctrl+Y.

A sample can only be submitted or approved with no failed checks. Warnings do not block it.
If the same name annotates and approves a sample, it is marked as provisional Gold.

**Detect seeds** runs on this computer without AI. It needs a plain background that contrasts with the seeds, and does not
choose classes. Always check for missed, merged or extra boxes. Clicking it again only adds seeds that are not outlined yet.

Each region has one class, so use the main problem when a seed has several. The default classes describe visible
condition only. Check them against the seed standard you follow; they are not an official purity or germination test.

**Download dataset** (on a dataset's page) gives you every photo, labelled copies with coloured outlines and a key, and
spreadsheets. Green is healthy, red is a defect, blue is foreign matter and purple has no class yet. It includes
unfinished work, so use **Export** for training data.

## Release contents

- `train.jsonl`, `val.jsonl`, `test.jsonl`: one chat-format record per text
- `coco_*.json`: boxes and polygons in original pixels
- `images/`, `provenance.json`, `README.md`

## Supabase (optional)

1. Create a project at supabase.com and note the database password.
2. Press **Connect**, copy the **Session pooler** connection string and put your password into it.
3. Paste it after `SEEDGROUND_DB_URL=` in the `.env` file in this folder. Keep that file private.
4. To copy your existing work: `cd backend` then `.venv\Scripts\python -m seedground.migrate`
5. Restart the app.

Records go to a private `seedground` schema that Supabase's web API does not expose. **The app reads photos and
release files from `data/`**, so a second computer using the same database will not see the pictures. Run
`set-storage-key.cmd` to also copy every photo to a private `seedground` bucket in Supabase Storage. If a password contains characters
such as `@` or `#`, percent-encode them (`%40`, `%23`).

## Data and limits

- Everything is stored in `data/`. Set `SEEDGROUND_DATA` to use another folder.
- On your own computer, the server only accepts connections from that computer. Without Supabase there is no login, and names are not verified.

## Sign-in

When `.env` holds both a Supabase database and `SEEDGROUND_STORAGE_KEY`, SeedGround requires a login. The first visit creates the
administrator. Other people choose **Request access** and cannot sign in until an administrator approves them under **Settings**.
They can also be approved in Supabase: Table Editor, schema `seedground`, table `access_requests`, set `approved` to TRUE (role: member). Supabase Auth stores the accounts and checks passwords; the `members` table
decides who may use SeedGround, so remove people in SeedGround and not only in Supabase. Sessions last 7 days.
Locked out: run `reset-password.cmd`. Keep public sign-up switched off in Supabase.

## Running it online (Render)

`render.yaml` and `Dockerfile` describe the service. In Render: New > Blueprint, choose the repository, and enter
- `SEEDGROUND_DB_URL`: Supabase > Connect > **Session pooler** address with the database password filled in (the direct address needs IPv6);
- `SEEDGROUND_STORAGE_KEY`: a Supabase secret key.

Create the administrator on your own computer first; online this is refused. Without both values the app refuses to start.
The free plan has no lasting disk and sleeps after 15 minutes without visitors, so there every photo and export (up to 50 MB) is stored in
Supabase before the app reports success. Dated backups are only made on your own computer: open SeedGround there once a week.
For your own domain set `SEEDGROUND_HOST`. Every push to `main` deploys again, with a few seconds of downtime.

## Fast annotation

1. On the dataset page, press **Outline** to draw boxes on every image nobody has started.
2. Open the first image. Check the box, then press a number key: it sets the class of every seed without one, and the standard texts are written.
3. Press **S** to submit and open the next unfinished image. **D** detects seeds, **←** and **→** move between images.

Photos of one lot always stay in the same split. If the photos of one seed share a file name ending (`00000_A1.jpg`), the
dataset page offers to use those endings as lots.

## Backups

All records are saved to `data/backups` when the app starts and every six hours, one file a day for 14 days. To restore into
an empty database: `cd backend` then `.venv\Scripts\python -m seedground.backup ..\data\backups\FILE.json.gz`.
Photos missing from `data/images` are downloaded again if photo copies in Supabase Storage are on.

## Development

```
cd backend && .venv\Scripts\python -m pytest
cd frontend && npm test && npm run build
```

`start.cmd` serves the last build, so run `npm run build` after changing the frontend.
