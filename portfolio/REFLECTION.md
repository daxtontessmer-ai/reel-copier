# Reflection

> Draft written from what happened during packaging. Daxton: edit it into your own voice before submitting.

I expected packaging Reel Copier to be the easy part, since the app already existed. Instead, handing it to a "stranger" turned out to be a test of the project itself. The first time I started the app from `main`, it showed a page with two buttons instead of the editor, because the home page had been overwritten by a version chooser. A new teammate would have quit right there. That one discovery changed the guide's first step, the troubleshooting section, and the top item on the "what's next" list.

The rule that everything had to be real shaped every decision. I couldn't write "it matches the original" without proving it, so Test 2 rebuilt a reel from its own clips. All 10 cuts landed on the exact frame, picture similarity averaged 0.989, and the audio lag was 0 ms. Test 1 was more honest still: the reel came out with every self-check passing, but one of my eight words quietly disappeared. That's a real bug I had never noticed, and I only found it because I tested like a first-time user instead of like the person who built it.

The AI tools did most of the mechanical work: running the app, taking screenshots, cutting the video, drafting pages. They also made confident mistakes. One script waited ten minutes for a button that never renders anything, and the install broke twice on OpenCV. Every claim still needed someone to check it against the screen.

The biggest lesson is that documentation is a form of testing. Writing "what doesn't work yet" forced me to look for it, and the list I found is more useful to me than another feature would have been.
