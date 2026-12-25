# vein

A small coding agent for Claude, written in [Blood](https://github.com/anomalyco/blood) 0.0.22. One native program, no third-party packages.

    vein                     chat in this folder
    vein "fix the tests"     do one task, then exit
    git diff | vein "review this"
    vein -c                  carry on with this folder's last conversation
    vein --help              all options

Sign in with `ant auth login` (ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart), or set `ANTHROPIC_API_KEY`. Usage is billed to that Claude Console account.

- **Tools:** read, write, edit, bash.
- **Permissions:** reading inside the folder is free. Edits, commands and anything outside the folder ask first. `--yes` turns all of that off, and there is no sandbox.
- **Project rules:** `AGENTS.md`, or else `CLAUDE.md`, from the folder is added to the prompt.
- **Conversations:** saved in plain text under `~/.vein/sessions`, readable only by you.
- **Network:** requests go through the system `curl`, because Blood's own TLS is unaudited.

## Build

1. Get Blood 0.0.22 from its [releases](https://github.com/anomalyco/blood/releases) and put `blood` on your `PATH`. Blood changes often, so other versions may not compile this.
2. Run `./build.sh`. It checks, tests and builds `./vein`.
3. Copy it somewhere on your `PATH`: `cp vein ~/.local/bin/`

`./e2e.py` (Python 3) runs the program against a fake Claude server, for free.

Experimental, and only tested on an Apple silicon Mac. It needs `curl` and `/bin/bash`. Use it on projects that are saved in git.

## License

[MIT](LICENSE)
