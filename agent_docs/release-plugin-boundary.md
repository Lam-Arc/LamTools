# Backend release plugin boundary

The Windows local packaging script and Windows CI release workflow must agree. Packaging aborts when a required directory is missing or an excluded directory is present under `resources/plugins/bundled`.

- Windows required: `imagegen`, `websearch`, `network-exploration`
- Windows excluded: `workflow`, `qq-bot`, `bili-scroll`, `excalidraw`

The network-exploration plugin is Windows-specific: the PyInstaller build prepares it on Windows and excludes it on other platforms. The release checks above are not an assertion that every platform ships these plugins. Git operations are provided by the command runner, not by a mandatory Git plugin. A source checkout must contain this contract; local development assistant instructions are not required to run CI.

Run the packaging boundary tests before releasing. Static checks supplement, rather than replace, verifying the actual bundled directories and packaged backend smoke tests.
