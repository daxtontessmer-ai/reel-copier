# Reflection (200-300 words) [DAXTON INPUT]

> **Daxton: this must be in your own words.** Below is the AI draft from the Nov 13 packaging (282 words). It does not yet answer every question in the reflection prompt. Rewrite it in your voice, keep it between 200 and 300 words, and delete this box and the notes at the bottom before submitting.

I expected packaging Reel Copier to be the easy part, since the app already existed. Instead, handing it to a "stranger" turned out to be a test of the project itself. The first time I started the app from `main`, it showed a page with two buttons instead of the editor, because the home page had been overwritten by a version chooser. A new teammate would have quit right there. That one discovery changed the guide's first step, the troubleshooting section, and the top item on the "what's next" list.

The rule that everything had to be real shaped every decision. I couldn't write "it matches the original" without proving it, so Test 2 rebuilt a reel from its own clips. All 10 cuts landed on the exact frame, picture similarity averaged 0.989, and the audio lag was 0 ms. Test 1 was more honest still: the reel came out with every self-check passing, but one of my eight words quietly disappeared. That's a real bug I had never noticed, and I only found it because I tested like a first-time user instead of like the person who built it.

The AI tools did most of the mechanical work: running the app, taking screenshots, cutting the video, drafting pages. They also made confident mistakes. One script waited ten minutes for a button that never renders anything, and the install broke twice on OpenCV. Every claim still needed someone to check it against the screen.

The biggest lesson is that documentation is a form of testing. Writing "what doesn't work yet" forced me to look for it, and the list I found is more useful to me than another feature would have been.

---

### Notes for your rewrite (delete before submitting)

The reflection prompt asks these questions. Facts you can use are next to each one; the opinions are yours to write.

| Prompt question | Facts from the package |
|---|---|
| Who is the next person and what do they need? | The overview names 3: a travel creator, a small travel/hospitality business, a new developer teammate ([overview.html](overview.html)). |
| Which tools did you try and use, how useful were they? | Claude Code (used), ChatGPT (used), Cursor Agent (tried) ([tool-log.md](tool-log.md)). Usefulness: [DAXTON INPUT] |
| Compare text vs visual versions (speed, clarity, omissions, best context) | See [text-vs-visual.md](text-vs-visual.md); add your own timings. |
| What assets did you reuse? | App screenshots and test evidence from Nov 13, the infographic, the demo video, your 11 camera clips for the before/after, [how-it-copies.html](how-it-copies.html). |
| What did you correct by hand? | [DAXTON INPUT] (only you know) |
| What remains unverified or limited? | Guide steps not yet personally re-run by you; song swap, phone use, copying a new reel "not re-tested"; tinted bars on letterboxed reels; layout match still low (0.29); render slower (176 s -> 244 s). |
| Which workflow will you keep using and why? | [DAXTON INPUT] (e.g. the score-change-revert loop, or the AI review step) |
