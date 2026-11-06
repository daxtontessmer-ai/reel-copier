# Reel Copier warehouse

Main is the entry point for the Claude and ChatGPT versions. Its landing page contains exactly two version pills. Branch source code remains on `claude` and `chatgpt`.

## Run the actual branch versions

From an authenticated Git checkout of this repository on main, use the Python environment containing the app dependencies:

```sh
python warehouse.py
```

Open http://127.0.0.1:8640/ . Claude opens on port 8641; ChatGPT opens on 8642. The runner fetches both remote tips at startup, prints their commit IDs, and starts each app from an isolated Git worktree with its own template data. Restart the runner after new pushes to load the latest versions. It never changes the branch source or your current checkout. A failed fetch/start fails visibly rather than showing an old version as current. Stop with Ctrl+C.

The main phase-16 Creator landing page is also the two-pill warehouse. Run warehouse.py to start the version apps before using those buttons. The original main Creator HTML is archived as legacy-creator.html.

GitHub stores source code; it does not execute this Python application. These local URLs require the runner on the computer viewing them. Cross-device access still requires a separately configured authenticated host, which has not been provisioned by this change.
