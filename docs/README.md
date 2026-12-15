# docs/

End-user guides and external specifications kept close to the source.

## Install guides (for release users)

- **[INSTALL.en.md](INSTALL.en.md)** — installation guide in English.
- **[INSTALL.it.md](INSTALL.it.md)** — guida all'installazione in
  italiano.

Both guides cover the full flow: download the release, run
`install-panel.ps1` or `install-panel.sh` from your client PC,
configure DNS + SSL, log in, and add game-server machines.  These
files are shipped inside every release bundle.

## Design system

- **[../design-system/arkmaniagest/MASTER.md](../design-system/arkmaniagest/MASTER.md)**
  — the living reference for the panel UI: colour and type tokens with
  their measured contrast, the cascade-layer contract, every primitive's
  API, layout and density, the accessibility checklist, and the rules (plus
  greps) any new page has to satisfy.  Read it before touching
  `frontend/`; when it and a page disagree, the page is wrong.
  To see the primitives rendered, run `npx vite` in `frontend/` and open
  `/uikit.html` — a dev-only harness that is never part of a build.

## When to update

- A new third-party API is added to the backend (e.g. a new cluster
  manager)  → add its spec + analysis here, not inline in the code.
- A spec/doc becomes irrelevant to the current integration  → delete
  it rather than let it rot.
