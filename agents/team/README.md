# FRIDAY Team Mode

Run FRIDAY with the usual launcher, or run `bash run_friday.sh --headless` to leave the voice service available without the interactive assistant terminal. Run the commands below from a second terminal in the same Python environment. A closed team terminal or locked screen leaves work running while FRIDAY and the machine remain on. A restart recovers work from local state.

## HOMIQ in Team-X

Starting FRIDAY brings Team-X online in the background for the goals that use it. Say **“Friday, open Team-X”** or run `python -m agents.team teamx-open homiq/client-acquision` to show the window. Closing that window leaves the background Team-X instance running. HOMIQ uses native Team-X tickets and employees with the FRIDAY Core model gateway. The previous scheduler is paused and its task history, prospects, and drafts are available in FRIDAY's terminal.

- Say **“Friday, team status”** for the latest recorded Team-X agent runs, or open the project in Team-X for ticket messages.
- Say **“Friday, tell the HOMIQ team to prepare a founder introduction”** to create a native ticket for the project lead.
- Run `python -m agents.team assign homiq/client-acquision Omar "Research buyer concerns" "Find and cite one specific public source"` to assign a named Team-X employee.
- Use the Team-X desktop for meetings and project controls. Use FRIDAY's draft terminal for the existing email and Reel review queue.

Keep Team-X and FRIDAY running to prepare provider-backed drafts from native tickets. Assign the email agent a FRIDAY email draft for a named opted-in contact, or tell the social agent to render a Reel for FRIDAY review. The ticket receives a draft ID or render job ID. Use `python -m agents.team teamx-jobs homiq/client-acquision` for that job's status and `drafts` to review the exact content. Reels render locally in the background. Sending or publishing requires FRIDAY's normal approval. Use `pause` and `resume` to control FRIDAY's draft queue and delivery, and the Team-X desktop to control its assignments.

### HOMIQ acquisition pipeline

Say **“Friday, start the HOMIQ team”** to activate the campaign, or use `start homiq/client-acquision`. It rechecks the initial accounts, watches public discussions hourly, and reviews the pipeline on weekdays at 10 a.m. Dubai time. A matched buyer reply, recorded consent, or a founder decision can trigger work early. Team-X owns the actual assignments.

Commands below are arguments to `python -m agents.team`.

```text
pipeline homiq/client-acquision
review-action homiq/client-acquision approved REVIEW_ID
record-action homiq/client-acquision "Published URL or introduction evidence" REVIEW_ID
pipeline-stage homiq/client-acquision reachable "Founder confirmed an introduction" "Ask for two walkthrough times" ACCOUNT_ID
approve-many homiq/client-acquision DRAFT_ID:VERSION DRAFT_ID:VERSION
record-reel homiq/client-acquision https://www.instagram.com/reel/POST_ID/ DRAFT_ID VERSION
pipeline-retry homiq/client-acquision WORK_ID
```

Use the manual review items for LinkedIn, community replies, and introductions. Approval identifies the exact copy to distribute. Record the public URL or actual introduction afterward. Campaign demo requests include a source code in the subject. Review the inbound reply and use `opt-in` to record permission before sending. With Instagram disconnected, open or export the Reel from the existing draft queue and record the public Reel URL after posting. The two earlier Reel drafts stay available for their own review.

## Set up a team

Create `projects/acme/goals/client-growth/goal.md` for a named goal, or `projects/acme/goal.md` for the project's default goal.

```markdown
---
schedule:
  time: "09:30"
  timezone: Asia/Kolkata
  days: [mon, wed, fri]
limits:
  seconds: 1800
  model_calls: 45
  tasks: 24
  drafts: 12
reel_links: []
---

# Objective
Find customers for Acme's SaaS through product education and opted-in outreach.

## Success criteria
- Find at least three qualified prospect companies and record sources.
- Prepare an original Reel about a customer problem and an opted-in demo offer.
- Record qualified replies and bookings after the observation window.
```

Use a schedule with just `every_minutes: 60` for hourly cycles around the clock. A started goal with this schedule resumes automatically when FRIDAY starts, unless the goal is paused. Remove the schedule to run only on command. Keep local time values quoted. Set `reel_links` to a list of public Instagram Reel links you want the team to consider. Put owned or licensed images and clips in `projects/acme/assets/`. The team snapshots the goal file for each cycle. Starting a paused cycle resumes that snapshot.

For a workstream-driven goal, add `continuous: true` under the interval schedule. Work starts as soon as an assignment comes due, including immediately after the previous batch if its cadence has already elapsed. Batches preserve history and execution budgets. Add `wake_on_activity: true` to pick up new matched replies, opt-ins, outcomes, and experiment reviews before the next due assignment. Give each workstream an `every_minutes` or `every_hours` cadence. An optional `after` list names earlier workstreams in the file whose tasks should finish before this one when both are scheduled together.

```sh
python -m agents.team goals
python -m agents.team templates
python -m agents.team agent acme/client-growth Morgan --template lead --instructions 'Delegate research and review all findings against our booking goal.'
python -m agents.team agent acme/client-growth Riley --template research --instructions 'Identify business problems and cite sources.'
python -m agents.team agent acme/client-growth Casey --template growth
python -m agents.team agent acme/client-growth Jamie --template email --instructions 'Draft useful replies and demo invitations for opted-in contacts.'
python -m agents.team agent acme/client-growth Sam --template social
python -m agents.team lead acme/client-growth Morgan
python -m agents.team start acme/client-growth
```

Templates provide optional default roles and instructions. The email and social templates grant the scoped tools for their channels. Supply both `--role` and `--instructions` for a custom general agent, or use `--instructions-file` for a long brief.

After the wake word, say **“start the HOMIQ team”** for a project with one goal. On first use, FRIDAY creates a lead, researcher, growth marketer, social producer, and email handler. The lead reads the goal and assigns work automatically. Existing rosters are used as-is. Say **“tell the HOMIQ team to compare boutique rental brokerages and sales brokerages”** to add a natural-language instruction, or ask a natural-language question about progress. FRIDAY reads the goal's task records and can follow up about the same team or cycle. For example, ask how the team is doing, then ask **“What did we achieve in the last cycle?”** Regular voice requests still go through FRIDAY's usual assistant.

After the wake word, say “start goal client growth for Acme,” “pause goal client growth,” “resume goal client growth,” or “team status.” Say “I’m going AFK” to silence team updates and hold outbound actions at the dispatch gate. Say “I’m back” to hear a recap and release previously approved work. These settings persist across restarts.

Use `board` for status and assignments, `findings` for reports and sources, `prospects` for research, and `events` for blocked actions and activity. `assign` adds work to an active or paused cycle. The team tracks each goal independently. Local SQLite data and review media live under `$XDG_STATE_HOME/friday-team/`, or `~/.local/state/friday-team/` by default, in a private directory keyed by this checkout.

## Review and score work

```sh
python -m agents.team drafts acme/client-growth
python -m agents.team preview acme/client-growth 11 --open
python -m agents.team approve acme/client-growth 11 2
python -m agents.team reject acme/client-growth 12 1
python -m agents.team reject-batch acme/client-growth 3:demo-offer
python -m agents.team outcome acme/client-growth bookings 1 'Demo booked after the December walkthrough' --experiment 4
python -m agents.team experiments acme/client-growth
```

Approval and rejection use the draft ID and reviewed version. Use the batch identifier shown by drafts to reject a whole batch from a specific cycle. Preview shows the destination account and local video file. Use `--open` to play a Reel, or ask FRIDAY to show a draft by ID, channel, or order. FRIDAY displays email drafts silently in the terminal and opens Reels in the default desktop player. Use `revise-email` to change a subject and body or `revise-reel` to change a caption. The new version returns to review. A strategy missing its target moves to review when its observation window and sample requirement have been met. The lead can revise it and start a new version, or you can enter a decision using `strategy-review`. Use `outcomes` for manual results and provider metrics.

## Connect Resend

Set these in FRIDAY's local `.env` or the FRIDAY service environment.

- `FRIDAY_RESEND_FROM` is the full verified sender identity, for example `Acme <team@example.com>`.
- `FRIDAY_RESEND_INBOX` is the reply address. Set up its inbound routing before use.
- `FRIDAY_RESEND_INBOX_ID` is optional. Set it to the ID of a Resend shared Inbox when FRIDAY should read that Inbox’s threads.
- `FRIDAY_RESEND_DOMAIN_ID` identifies the verified sending domain. Configure SPF, DKIM, and DMARC.
- `FRIDAY_RESEND_BUSINESS_ADDRESS` is the company name and mailing address included in the footer.
- `FRIDAY_RESEND_READ_KEY` needs access to read domains, sent email, and received email. Resend calls this Full access. The FRIDAY adapter exposes only the reads it needs.
- `FRIDAY_RESEND_SEND_KEY` can use Sending access, restricted to the sender domain.
- `FRIDAY_RESEND_DAILY_LIMIT` defaults to 20 per rolling 24 hours for this checkout. Set it according to your account and audience.

Use `opt-in acme/client-growth contact@example.com 'Evidence of explicit opt-in'` for people who have opted in to receive your messages. Research alone leaves contacts in the prospect board. FRIDAY polls the configured inbox, recognizes opt-out requests, and threads replies using message headers. Use `unmatched` and `match-reply` for ambiguous messages. Use `opt-out` to suppress a contact manually. A provider complaint pauses the sender. After investigating and addressing the complaint, use `resume-email "Remediation notes"` to allow fresh drafts for review. A send with an uncertain result may require checking the Resend dashboard and recording the result with `reconcile`.

Use `email-history` for each recipient, sequence step, provider status, and matched reply. Approve the initial message and each follow-up by exact draft version. Once approved, FRIDAY sends up to two threaded follow-ups, each at least 48 hours after the last accepted message and only once Resend reports that message delivered. An incoming email from the recipient holds the sequence for review. Existing Resend mail sent outside FRIDAY stays outside these sequences. Set `personalized_email: true` in a goal to require a company prospect, source, specific detail, and distinct body for each draft.

[Resend receiving](https://resend.com/docs/api-reference/emails/list-received-emails) · [Resend Acceptable Use Policy](https://resend.com/legal/acceptable-use)

## Connect Instagram and optional GPU rendering

For file upload, configure an Instagram professional account through Meta's Facebook Login for Business integration with publishing and insights access. Set `FRIDAY_INSTAGRAM_ACCOUNT_ID`, `FRIDAY_INSTAGRAM_TOKEN`, and optionally `FRIDAY_INSTAGRAM_API_VERSION` (defaults to `v27.0`). Restart FRIDAY after changing connector settings. A Reel can be rendered and previewed locally before you connect an account. Opening a draft that has no destination after connecting links it to that account and shows the caption in the terminal. After previewing it, say **“Upload the draft to Instagram.”** That voice command approves the exact Reel version you previewed and queues the upload and publish automatically. FRIDAY reports publication after Meta confirms it. A new draft version needs a fresh preview.

Set `FRIDAY_REEL_SCRIPT_MODEL=gemini-4-hydrogen-high` to polish storyboards with the installed Antigravity CLI. Set `FRIDAY_REEL_AGY_USE_API_KEY=1` to use the existing Gemini API key. Without that flag, the CLI uses its own signed-in profile. A failed polish leaves the original draft script available for rendering.

The local renderer uses Kitten TTS and FFmpeg. Each scene has its own on-screen items, layout, and spoken narration. It uses animated graphics when a scene has no footage. Optionally set `FRIDAY_COMFY_URL` and `FRIDAY_COMFY_WORKFLOW` to a trusted private ComfyUI instance and the path to its exported API-format Wan 2.2 workflow. Put `{{PROMPT}}` in one prompt text input and set the workflow to output MP4. FRIDAY uses the local renderer if the GPU worker is unavailable.

[Meta publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing) · [Meta insights](https://developers.facebook.com/docs/insights/guides) · [ComfyUI Wan 2.2 setup](https://docs.comfy.org/tutorials/video/wan/wan2_2)

### Recurring workstreams

An interval schedule can set `wake_on_activity: true`. While FRIDAY is running, new matched replies,
recorded opt-ins, logged customer outcomes, and experiments ready for review can start the next cycle
as soon as the goal is idle. Goals with configured workstreams skip routine checks when nothing is due.
Activity is saved during AFK and pauses. Paused goals resume on command, and outbound approvals still apply.

Goal front matter can define `workstreams` with `id`, `capability`, `title`, `instructions`, an optional
`every_hours` interval, and up to three optional public `queries`. A workstream goes to an existing agent
with the matching template capability. The board shows missing capability or budget blockers. The lead
can delegate additional work and targeted public searches from the evidence it sees. Use
`python -m agents.team deliverables acme/client-growth` to list community replies, campaign plans and
other text assets. Add the deliverable ID to read the full text and sources. The `drafts` command
shows the email and Reel review queue. `reel_interval_hours` optionally paces new autonomous Reel drafts
and holds new renders while one is awaiting publication or review.

