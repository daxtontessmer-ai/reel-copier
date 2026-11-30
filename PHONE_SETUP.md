# Use Reel Copier on your iPhone

The app keeps running on the Mac. The phone is a window onto it. Nothing is uploaded to a server you don't own.

`sh start.sh` with no extra flag is unchanged: this Mac only, at http://127.0.0.1:8616, no password.

## Tonight, before this is merged

The phone changes are on the branch `cursor/phone-remote-access-e126`. `sh start.sh --remote` by itself checks out `claude`, which does not have them yet. Use:

```sh
cd ~/reel-copier
git fetch origin
git checkout cursor/phone-remote-access-e126
sh start.sh --no-pull --remote
```

After it is merged into `claude`, the everyday command is just:

```sh
cd ~/reel-copier
sh start.sh --remote
```

## On the Mac

1. Run the command above. Leave the Terminal window open.
2. The script prints three lines that matter:

   - `Password: …` (also saved in `phase-16-cloud-1/.reel-token`, which git ignores)
   - `Phone URL (same Wi-Fi): http://<lan-address>:8616/quick`
   - `Phone URL (Tailscale): http://<100.x-address>:8616/quick` when Tailscale is running on the Mac. If it says Tailscale is not running, install it (free) on the Mac and the iPhone, sign in to the same account, then run `tailscale ip -4`.

3. This Mac's own browser at http://127.0.0.1:8616/quick does not ask for the password.
4. If macOS asks to allow incoming connections for Python, allow it.
5. The script runs `caffeinate -dimsu` so the Mac stays awake until you press Ctrl-C. If you started the server some other way, run `caffeinate -dimsu` in a second Terminal window and leave it there. Closing the lid or letting the Mac sleep drops the phone.

## On the iPhone, same Wi-Fi

1. Open Safari.
2. Go to the **Phone URL (same Wi-Fi)** the Mac printed. It looks like `http://192.168.x.x:8616/quick`.
3. Type the password. Safari remembers it.
4. Tap the Share button, then **Add to Home Screen**. The name is Reel Copier. Tap Add.
5. Open the new icon. It has its own login, separate from Safari, so type the password once more inside the icon. After that the icon remembers it.
6. Pick a template, upload clips from the camera roll, tap **Render my reel**. When it finishes, tap **Save video**. The file goes to the Files app, in Downloads. From there you can move it to Photos.

Away from home, use the **Phone URL (Tailscale)** the same way. Tailscale encrypts the path. Home Wi-Fi does not: anyone else on that Wi-Fi could see the password, so use a network you trust, and don't forward this port to the internet.

There is no service worker. Add to Home Screen does not need one, and a service worker would not install over the plain `http://` link the phone uses on Wi-Fi. Nothing from the API or the videos is cached by the app.

## Stop

Press Ctrl-C in the Terminal window. Next time, `sh start.sh` (no `--remote`) is this Mac only again.
