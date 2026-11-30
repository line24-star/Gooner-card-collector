---
title: Why did the app stop by itself?
category: Troubleshooting
order: 10
---
The app stops when you close its window. In a browser tab it shuts down about 15 seconds after
the last tab closes, so it doesn't keep running in the background. Just start it again: the
program, or `start.bat` if you run the app from its source.

If you don't want this, use `start-dev.bat`, or set `MCO_AUTO_CLOSE=false` in `.env`.
