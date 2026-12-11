## Git
- After committing, push straight to `main` (origin: https://github.com/naufalhanifr/pantau.git) without asking. No feature branches or PRs; the user works solo.
- The repo must stay private. Before pushing, check: `curl -s -o /dev/null -w "%{http_code}" https://api.github.com/repos/naufalhanifr/pantau` (404 = private, 200 = public). If it is public, hold the push and warn. `gh` is not installed on the user's Mac.

## Docs (Obsidian vault)
- Requirements live in the vault: `/Users/admin/Work/Evora Studio/Knowledge/Projects/Pantau/`. Read `00. Pantau.md` first, then only the relevant sections of `01`–`05`. If a requirement is not there, ask; do not guess.
- When behavior, API, schema, UI or architecture changes, edit the affected section of `01`–`05` in place (current state only) and add one row on top of `07. Revisi.md` (Tanggal | Dokumen | Bagian | Perubahan | Sumber). `00`–`05` have no `## Revisi` section.
- Never edit `Knowledge/Global Standards/` or other projects.
