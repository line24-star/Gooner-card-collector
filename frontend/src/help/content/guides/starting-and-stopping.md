---
title: Starting and stopping the app
category: Basics
order: 20
---
**To start:** double-click the program (`MediaCollectionOrganizer`), or `start.bat` in the app
folder if you run the app from its source. The app opens in its own window after a second or
two. With `start.bat` the first launch installs what the app needs and takes a minute or two.

**To stop:** close the window. There is no Stop button in the app's own window, because
closing it is all it takes. In a browser tab the top bar has a **Stop** button and a light that
shows whether the app is running; on a narrow window the button is the **⏻** icon and the light
has no word next to it. The button asks first ("Stop the app?"). Your collection is saved as you
play. To play again, start the app the way you started it: the program, or `start.bat`.

Starting the program a second time while it runs opens another window on the same game.

The window is Microsoft Edge (or Google Chrome or Chromium) showing only the app, without an
address bar or tabs. If none is installed, the app opens as a tab in your browser instead; then
it stops about 15 seconds after you close the last tab, so that reloading the page doesn't stop it.
`start.bat --tab` always uses a browser tab.

Settings your browser remembered for the app (sound, card size, tours you have seen) start
fresh in the window. Your cards, coins and tags are not affected: they are kept by the app,
not by the browser.

## Where your progress is kept

Your cards, coins and tags are in a folder named `data`.

- Started with `start.bat`: in the app folder.
- The downloaded program: in your user account. On Windows that is
  `%LOCALAPPDATA%\MediaCollectionOrganizer`, on a Mac
  `~/Library/Application Support/MediaCollectionOrganizer`, on Linux
  `~/.local/share/MediaCollectionOrganizer`. A newer program file finds it there again.
- A folder named `data` next to the program is used instead (a portable copy, for a USB drive).

To move your progress, close the app and copy the `data` folder: next to the program, or into
the folder named above. The app never moves it by itself. **Open the log folder** on the Player
page shows where it is: the logs are inside `data`.

Developers can use `start-dev.bat`: a console, a browser tab, and it keeps running when tabs close.
See also: [Why did the app stop by itself?](#help:why-did-it-stop)

## Another program uses the same port

Some programs use the same address as this app (many local apps and dev servers also use port 8000).
You can run both. When the usual port is taken, the app starts on the next free one and opens
its window at the right address by itself.
