# Archive

Retired branch tips, kept reachable from this branch and copied under `archive/<branch>/`.
The root of `Archive` is the `claude-loop` tip, which already contained `master`, `cloud-snapshot`, and `ui3-creator`.
`cloud-1` and `claude-merged-main` were merged in, because they are not ancestors of `claude-loop`.
Each folder is that branch's tree at the tip below. None of the tips contained `node_modules`, `__pycache__`, `.cache`, `browser-previews`, or `.venv`, so nothing was left out of the folders.
Lightweight tags `archive/<branch>` point at the same commits. The original commits were not rewritten.

| Folder | Source branch | Tip | What it was |
| --- | --- | --- | --- |
| `archive/master/` | `master` | `59cd4d05e873e45066beca3e56515136fc830630` | Early line. Tip message is "Log Layer 13 session" (2026-10-30). Ancestor of both claude and main; the default branch is main. |
| `archive/cloud-snapshot/` | `cloud-snapshot` | `8c7b71c7068b4b899aa33e156d41183e56e57982` | Pill-per-template UI. Tip message is "UI: pill per template with dropdown sections" (2026-11-02). Ancestor of both claude and main. |
| `archive/cloud-1/` | `cloud-1` | `7fa6ece398a22d12a8598a43c065eadd8a4e9faa` | DZ0du caption-band OCR, typewriter words, and the captions self-check (2026-11-04). Later merged into claude by de801e0, which kept claude's side. |
| `archive/ui3-creator/` | `ui3-creator` | `94c354a337f34155f2f8cdc3685c25df9a1beb2b` | UI 3 "Creator" as the main page, with the classic editor at /classic (2026-11-04). Merged to main as pull request #2. |
| `archive/claude-merged-main/` | `claude-merged-main` | `adad9ceb8349ec0e14bd9d40c965ae1692df5083` | Superseded merge of cloud-1 into an older claude (2026-11-04). claude later merged the same cloud-1 tip as de801e0 and kept its own resolution. |
| `archive/claude-loop/` | `claude-loop` | `dc0ecd79ec92f09ff6d0ac87c9030473c86af655` | Leftover local changes before switching to claude (2026-11-05). This Archive branch starts here. Both commits that main lacks are already on claude. |
