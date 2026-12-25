# AI-assisted contributions

AI can help you contribute to Picochess, but you remain the person submitting the change. Treat AI output as a draft to inspect and test, not as a guarantee.

## Before asking an AI to code

1. Start from an accepted, focused GitHub issue. Link its number in your request.
2. Read the whole issue and any maintainer comments. Ask questions on the issue if the intended behaviour is unclear.
3. Work in your own fork and a branch for that issue. In Codespaces or a local terminal, run:

   ```bash
   ./scripts/contribute ISSUE_NUMBER
   ```

   This creates an issue-named branch and checks that the issue exists.

## Optional code navigation

`code-index` runs locally and can index a checkout with PicoChess stopped.
Both setups below disable automatic file watching. Run `build_deep_index`
before the first symbol lookup in a new session and after switching branches
or pulling changes.

### Codex CLI and VS Code

Follow the setup in [codex-config.toml.example](codex-config.toml.example).
Git ignores your local `.codex/config.toml`.

### Claude Code

Open Claude Code in the PicoChess root and ask:

> Set up code-index for this checkout using CONTRIBUTING-AI.md. Check the
> existing installation and registration first. Tell me when to restart Claude Code.

On Linux or macOS with `pipx` installed, run these commands from the repository
root. Check `pipx list` and `claude mcp get code-index` first. Skip the install
if version 2.17.1 is already available. Skip registration if the server already
points to this checkout.

```bash
pipx install code-index-mcp==2.17.1
command -v code-index-mcp
```

Once the command prints the executable path, register the server:

```bash
claude mcp add --scope local \
  --env FILE_WATCHER_ENABLED=false \
  --env ADDITIONAL_EXCLUDE_PATTERNS=books,gamesdb,tablebases,mame_emulation,mame,logs,rlogs,release-assets,tmp,uploads,rodent3,rodent4,lc0_weights,.mypy_cache \
  --transport stdio code-index \
  -- "$(command -v code-index-mcp)" --project-path "$PWD"
claude mcp get code-index
```

On Windows, run these commands in PowerShell from the repository root. They
install the server in its own virtual environment, so `pipx` is not needed. Check
`claude mcp get code-index` first, and skip the steps that are already done.

```powershell
$codeIndex = "$HOME\.venvs\code-index-mcp"
python -m venv $codeIndex
& "$codeIndex\Scripts\python.exe" -m pip install code-index-mcp==2.17.1
```

Once the install succeeds, register the server from the same PowerShell window:

```powershell
claude mcp add --scope local `
  --env "FILE_WATCHER_ENABLED=false" `
  --env "ADDITIONAL_EXCLUDE_PATTERNS=books,gamesdb,tablebases,mame_emulation,mame,logs,rlogs,release-assets,tmp,uploads,rodent3,rodent4,lc0_weights,.mypy_cache" `
  --transport stdio code-index `
  -- "$codeIndex\Scripts\code-index-mcp.exe" --project-path "$PWD"
claude mcp get code-index
```

Local scope keeps the registration private to this checkout. Start a fresh
Claude Code session and run `/mcp` to check that `code-index` is connected.

### Verify the index in either client

> Use code-index to run `build_deep_index`. Call `get_symbol_body` for
> `MainLoop.need_engine_analyser` in `mainloop.py`. List its callers and
> verify the call sites with `search_code_advanced`.

The two callers in `mainloop.py` are `MainLoop._start_or_stop_analysis_as_needed`
and `MainLoop.process_main_events`.

## A useful prompt

Tell the AI:

```text
I am contributing to Picochess for GitHub issue #NUMBER.
Read AGENTS.md and the issue before editing. Explain the smallest safe plan,
make only the changes needed for the issue, and run the relevant tests using
the repository virtual environment. Do not commit, push, or create a pull
request. Show me the changed files and any limitations.
```

Give the AI the issue text, screenshots, logs with private details removed, and the result you expect. Ask it to explain anything you do not understand.

## Review the change yourself

Before submitting, check:

- Does it solve the issue, rather than a different problem?
- Are the changed files ones you would expect?
- Did it add passwords, API keys, personal paths, generated files, or unrelated refactoring? If so, stop and ask for help.
- Did the tests run? If not, say so honestly in the draft PR.
- If it changes web UI behaviour, did you try it in a browser? If it changes board/clock behaviour, explain what hardware testing was or was not possible.

Then run:

```bash
./scripts/submit-contribution
```

The script shows the changes, runs the unit tests unless you explicitly skip them, asks before staging everything, creates a commit, pushes your branch, and opens a draft PR. You can leave the PR as a draft while asking questions.

## Boundaries for AI tools

Do not give an AI your GitHub token, passwords, Wi-Fi credentials, or private Picochess logs. Do not let it delete files, rewrite history, force-push, or make unrelated “cleanup” changes without understanding and approving that action. Use a fresh branch for each issue.

If the AI is uncertain, that is useful information to include in the PR. Maintainers prefer a small, honest draft over a large, unexplained change.
