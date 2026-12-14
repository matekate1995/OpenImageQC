# Contributing to OpenImageQC

Start with the included demo. Open an issue describing the smallest reproducible case before a large change. Synthetic fixtures make checks easier to share and rerun. Keep private customer files and credentials out of reports, commits and screenshots.

## Development

The browser tool is a self-contained HTML file. Keep its assets and scripts local so that opening a downloaded copy works without a server or a build step. Maintain both translations, keyboard operation and the original-file guarantee. The optional Python app uses Tkinter, a worker thread and a queue. Only the worker should make API calls. Keep file moves disabled by default.

For a pull request, explain the change, add a regression test when applicable, run the checks in the README and list any platform or integration tests you could not run. Do not send images to a live API in automated tests.

Useful first contributions include improved handling of transparent images, additional translations and benchmarks for similar-image detection across export formats.
