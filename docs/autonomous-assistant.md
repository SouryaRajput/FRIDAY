# Using FRIDAY for multi-step work

Start FRIDAY with `./run_friday.sh`. Speak or type requests in its terminal. The separate HTTP chat endpoint still uses the legacy conversation handler.

## Use a signed-in browser tab

1. On Linux run `python Core/browser_host.py --install` from this checkout. Repeat after moving the checkout. This registers the host for Brave, Chromium and Google Chrome in their default user data directories.
2. In Brave open `brave://extensions`, enable Developer mode and choose **Load unpacked**. Select the **browser_bridge** directory in this project. Chromium and Chrome have the same controls at `chrome://extensions`.
3. Open the relevant tab and click **FRIDAY Tab Control**. **ON** grants access. A second click while active disconnects. **II** means paused. Click again to resume after manual input, sign-in or changing tabs. A different site needs a fresh grant.

FRIDAY uses the top-level page and visible, uniquely labelled controls. Cross-origin frames, protected browser pages, password entry and unlabelled controls may require manual interaction. Supported file uploads require approval and are limited to 600 KB. Use a trusted tab. The tool filters common sensitive strings but cannot reliably detect all private information.

With no connected tab, repair uses Linux accessibility where available, then local OCR. Hyprland needs grim for region capture and a running ydotool daemon for pointer clicks. AT-SPI uses the system Python and PyGObject. OCR uses the installed English libtesseract 5 engine with an in-memory six-image cache. Set `FRIDAY_PERSISTENT_OCR=0` to use the subprocess recognizer. No idle screen polling is required.

## Explain what is on screen

Say “Explain the current slide” or “Explain the current PDF page.” FRIDAY uses readable page content and explains the topic. A browser PDF text layer is used when the viewer exposes it. For built-in or image-only viewers, FRIDAY reads the screen with local OCR. Zoom in if the page is hard to read.

Say “Summarize this article” for the whole article. Grant FRIDAY access to the article tab so it can read below the fold and follow same-site article pagination. If part of the article is unavailable or the reading limit is reached, FRIDAY labels the answer as partial.

## Floating results

FRIDAY starts a small results viewer when it has something useful to show on a graphical desktop. News opens sourced headline cards. Weather can show the current conditions and a temperature range chart. Travel plans open as an itinerary and cost breakdown. Search previews include the original sources and an **Open in browser** button.

Try “Show me a screenshot,” “Show image /absolute/path/to/photo.png,” “Show the last visual result side by side,” “Why did you show that?” or “Close all result windows.” Start a request with “Just tell me” to keep it voice-only. Use **Why this is shown** on any card to see its purpose.

After two visual answers, say “Show those results side by side” to compare them in separate windows. Each answer keeps its own cards.

Say “World news” for a short briefing or “Latest news about Russian airstrikes” for coverage of a specific topic. FRIDAY reads what happened and a short detail from the publisher when available. Each news card shows the full headline, publisher, publication time, and available summary. Publisher photos load in the background, and **Read full story** opens the original report.

With a news card open, say “Tell me more about this story.” FRIDAY reads additional details from the original report and adds them to that card. If several news windows are open, select the story you want first.

Say “Next story” or “Previous story” to switch tabs in the current news popup and hear the selected story’s summary. FRIDAY stops at the first or last story.

Hyprland positions floating windows on the active monitor. Four windows are used at most by default, with extra cards grouped into tabs. An explicit request for more windows is honored when the screen can fit them. PyQt6 must be installed in FRIDAY's Python environment. If the viewer is unavailable, speech and terminal results continue.

## Prepare a Robu cart

Discuss the project requirements, then say “Prepare a Robu cart for this prototype.” FRIDAY uses the recent discussion to find essential parts, checks product availability, and verifies quantities on the cart page. It leaves the cart open and gives you the links and any unmatched items in the terminal. It stops at the cart for you to review.

Grant FRIDAY Tab Control once on the Robu tab. If Robu shows a browser check, complete it in that tab before granting access. Reload the extension if you updated it, or load it from the current checkout if the project moved.

## Try these tasks

- **Make a trip to Ladakh.** Specify dates, total INR budget, party size, duration and origin as requested. Correct a plan with “Actually, make the budget ₹30,000.” Costs are estimates based on search results. Check quoted fares and conditions before travelling. No bookings are made.
- **Push and deploy on Vercel.** Use a trusted GitHub checkout with an existing upstream branch, npm lockfile, build script, authenticated Git and Vercel CLI, and a linked `.vercel/project.json`. When no global Vercel command is present FRIDAY tries the cached CLI using `npx --offline --yes vercel@67.0.0`. Supply the absolute project folder on first use. Review the selected files, branch and project. A push can itself trigger production. The CLI defaults to a preview unless production is explicit. Project scripts run with your account permissions. The health check requires a nonempty HTTP 200 at the deployment root. Private previews may require manual verification.
- **Fix the error on my screen.** Keep the relevant window visible. For a monitor alert, show the affected endpoint. FRIDAY can check visible Render or Vercel public endpoints and inspect dashboards and logs. Sign in yourself when prompted. If a grant is paused, reactivate it before replying.

Ask “What are you doing right now?”, say “Stop” to cancel active work, or “Continue from where you left off” to reopen the latest checkpoint. A command already sent to another system may finish. FRIDAY avoids replaying a publish when the previous outcome is unknown.

## Local state and verification

“Remember I depart from Patna”, “Show my preferences” and “Forget that” manage confirmed preferences. Forget removes the latest preference, not the conversation transcript or task history. Task checkpoints, inferred workflows and preferences live in `~/.local/state/friday/goals.sqlite3`. Override the directory with `FRIDAY_STATE_DIR`.

Run the following from the project directory with the FRIDAY environment active. The audio benchmark requires cached Kitten acknowledgements from startup. The DOM fixture uses the locally installed Playwright Chromium build.

```sh
python -m pytest -q tests/test_missions.py tests/test_screen_requests.py
OMP_THREAD_LIMIT=1 HF_HUB_OFFLINE=1 python -m tools.bench_friday
uv run --no-project --with playwright python tools/bench_tab.py
```

The timing fixtures exclude microphone recognition, physical audio output, the browser extension transport, and actual pointer dispatch. The desktop fixture uses sparse synthetic images. The workflow tests use simulated providers, local temporary Git projects and simulated publish responses. Run live acceptance checks in a test account before relying on unattended actions.

## Desktop and conversation updates in bridge 1.1

After updating, reload **FRIDAY Tab Control** on the browser extensions page, then grant the tab again. Restart the FRIDAY process to load Python changes. There is no need to register the host again if the checkout has not moved.

- “Scroll down” and “Scroll up” use the connected tab directly. A page at its boundary reports that it did not move. Nested scroll panels may still need manual input.
- “Repeat your last answer” and “What did I just ask?” use recent local conversation. Explicit conversational corrections can use up to eight filtered messages with the fast provider. Screen and action requests keep their normal routes.
- A screen repair or desktop-using mission holds control while it works. If the target changes during an approval, FRIDAY can reject the action and request a new observation. OCR clicks require a unique complete label, with every word at least 78% confident. Ambiguous, partial and faint labels may require manual assistance.

Adapted from Opensky revision `4c1b65e`, particularly `app/conversation.js`, `app/pointing.js`, `app/chat-completions.js` and the desktop turn checks in `app/main.js`. See the [MIT license and copyright notice](licenses/opensky-MIT.txt). FRIDAY continues to use its Python runtime, Linux desktop tools, browser extension and configured voice provider.

## Terminal commands, RAM and downloads

After restarting FRIDAY, use voice or the FRIDAY terminal. Examples include “Which process is using the most RAM?”, “Run free -h in the terminal”, “Run git status”, “Install VLC” and “Download https://example.org/file.pdf” with a real public file URL.

RAM usage comes from a local snapshot. FRIDAY ranks visible individual processes by resident memory (RSS). Several processes belonging to one app are counted separately. This lookup and supported direct commands work without a model call.

- Common diagnostics such as `free -h`, `df -h`, `uptime` and `ps -eo pid,comm,rss --sort=-rss` run directly. Additional supported file and repository commands show the exact command and working directory for confirmation. Commands run in FRIDAY's working directory with a restricted environment. Pipes, redirects, arbitrary scripts and elevated commands are unavailable in this path.
- FRIDAY streams explicitly requested public HTTPS files into Downloads, rejects local network destinations and existing names, and reports the byte count and SHA-256. A download proposed by a different workflow still needs confirmation. Files are limited to 2 GiB with a 512 MiB disk reserve. Downloaded files are never launched by this tool.
- Say “Look up the app GNOME Calculator,” then “Download it.” The lookup reports the source. The download installs the exact signed Flathub app for your account and verifies the launcher is visible in the Linux app menu. An installed compatible runtime is reused.
- Say “Download the package tree,” “Download Tailscale,” or “Download RFC 9110.” FRIDAY saves the archive or document in Downloads, verifies any publisher checksum, and reports the source in the terminal. For stale Pacman links, it reads fresh metadata and tries the configured HTTPS mirrors without refreshing the system package database. Tailscale also has a publisher fallback. Neither a package download nor a document download runs the file.

### Named packages and publisher files

“Download Claude Code” checks Anthropic’s Linux release manifest, asks before saving, and verifies size and SHA-256. “Download Cloud Code” asks you to choose Anthropic or Google before making a request. The Google option downloads a VSIX and checks its extension identity. “Install Claude Code” asks separately before placing the verified executable at `~/.local/bin/claude`. It leaves existing commands untouched. This manual installation does not configure your shell, sign you in or manage updates.

Use an explicit ecosystem prefix for packages such as “Download npm typescript” or “Download AUR …”. These save archives or source recipes. For an exact public file, give the HTTPS URL or say “Download filename.pdf from publisher.example” so FRIDAY can search that publisher’s site. If two products share a name, supply the publisher or exact app ID. A missing listing, unavailable publisher, or unverifiable file is reported as a blocker.

The general mission planner accepts one validated function call per turn. After two unsuccessful native attempts it requests a JSON decision. Invalid calls never reach the executor. A download or installation requires a tool receipt. A search result alone cannot confirm either. Failed missions are logged as stopped. Use `python -m pytest -q tests/test_planner_recovery.py tests/test_workstation.py` to replay the voice transcript and failure cases offline.

## Shared mission runtime

Voice tasks, scheduled goals, screen repairs, and the background manager's research and react entry points use `Mission`. A local fast command still runs directly. For an unresolved chat-like request the voice pipeline can ask the fast model whether the user wants action. The decision has no tool arguments and grants no permission. A failure of that check leaves the original conversational route intact. The check can add network latency. It receives filtered text and at most two recent user turns.

The general planner selects from a scoped tool catalog with argument types, permissions, expected outcomes and verification instructions. Attach reviewed capabilities through `ToolRegistry`. An individually named command for every combination is unnecessary. An unavailable capability still limits what the assistant can do. Travel, package download and deployment keep their dedicated checks. Explicit legacy graph and PRD workflows retain their own executors.

- Short read-only decisions can use the fast tier. Complex planning, repairs, verification and retries prefer the complex tier. On a complex provider outage a read-only decision can use the fast pool. The actual model and cost depend on provider configuration.
- Each job keeps a local SQLite checkpoint under `FRIDAY_STATE_DIR` or `~/.local/state/friday`. The journal records up to 96 recent decisions, observations, corrections and recovery events. The model sees a bounded selection of recent and relevant older evidence. Filtering reduces exposure, but saved observations can still contain personal information. Use “Actually, …” to correct a single active job, “What are you doing?” for progress and “Continue from where you left off” to resume. Resuming does not undo prior actions.
- Failed tool calls trigger a diagnosis and revised plan. Exact failed calls are suppressed until clarification, correction or resume. The runtime keeps a separate record of dispatched changes. A failed verifier can request up to two additional checks. Four consecutive failures or the step limit stop the run.
- Screen repair starts with a fresh observation, restricts available capabilities, and checks fresh evidence against the original symptom before accepting recovery. A diagnosis alone is an incomplete repair.
- For coding tasks the planner can propose an exact edit to an existing source file under FRIDAY's current working directory. It must first inspect the file. Review the displayed diff before approving. The edit checks the original digest again, checks Python syntax where applicable, replaces the file atomically and reads it back. This does not run the project, its test suite or arbitrary scripts.

### Regression and live evaluation

Run `python -m pytest -q tests/test_shared_runtime.py` for the offline regression gate. It includes 200 deterministic combinations of ten file lookup and cross-check templates, varied records, transient read failures and misleading file contents. The planner and tools are simulated in this gate. It tests runtime behavior, not model intelligence.

Use `python -m tools.eval_missions` for a JSON report, including median and p95 run times and false completions. Run `python -m tools.eval_missions --live --offset 15 --count 1` in a separate process to evaluate an actual configured model with synthetic read-only tools and temporary task state. Live mode consumes provider quota. Success requires the correct answer, every required record read and a verified job. A failing case returns a nonzero exit status. These times measure whole synthetic jobs, not voice latency.

### Live laptop checks

Run `python -m tools.live_laptop ram kernel lookup compare code large audit` from the FRIDAY checkout. Pass fewer names to run a subset. The first two checks use local process and terminal tools. The others consume configured provider quota. The runner calls the mission engine with text and logs the local router category separately. It does not test microphone input, audio, browser sessions or desktop control.

The runner works in a temporary directory and allows file operations there without interactive prompts. It uses real tools on a copy of the dependency list, small inventory and Python fixtures, and an inventory of directory names, file extensions and sizes generated from Git HEAD. Filtered observations can reach the configured providers. The runner checks disk outputs against independent expected values and runs the edited Python fixture under Linux Bubblewrap with network isolation. A missing dependency, failed output check or incomplete mission fails the run. Outputs are temporary.

For normal missions, `table_query` reads local CSV documents, applies an exact filter or all rows, groups values and computes sums, counts, means or extrema. It can save a new CSV with an approval and a model review of the query. It never overwrites an existing output. Limits include 32 MB per input, 500,000 rows and 20,000 groups. Saved files are reported even if the final planner call fails.
