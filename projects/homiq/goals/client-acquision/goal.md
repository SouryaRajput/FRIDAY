---
engine: teamx
acquisition:
  timezone: Asia/Dubai
  demo_mailbox: info@homiq.buzz
  offer: A 15-minute walkthrough of WhatsApp qualification and viewing handoffs for Dubai Marina leasing teams.
  watch_queries:
    - 'site:reddit.com/r/dubairealestate WhatsApp leads agent'
    - 'site:reddit.com/r/Dubai_Real_Estate Property Finder Bayut WhatsApp leads agent'
    - 'site:reddit.com/r/UAERealEstateNetwork WhatsApp lead handoff Dubai broker'
limits:
  seconds: 1200
  model_calls: 20
  tasks: 12
  drafts: 8
reel_interval_hours: 48
personalized_email: true
workstreams:
  - id: leasing-cohort
    capability: research
    title: Verify new Dubai Marina leasing accounts and update prospect board
    every_minutes: 20
    instructions: >-
      Work the active cohort. Check prior evidence. Save up to three new company-level prospects
      using the prospect action and cite the exact public listing and official page in findings.
      Record the next qualifying question and a viable permission or intro route, or say what is
      missing. When the cohort has five actionable accounts, update a single material signal,
      test a real blocker or name the trigger needed to resume the search.
    queries:
      - 'site:propertyfinder.ae/en/broker Dubai Marina independent residential leasing WhatsApp broker'
      - 'site:propertyfinder.ae/en/rent Dubai Marina 5242 Top Class White Co McCone apartment'
      - 'Dubai Marina residential leasing brokerage team leasing manager WhatsApp active listings'
  - id: buyer-language
    capability: research
    title: Watch public Dubai real estate discussions for fresh buyer evidence
    every_minutes: 45
    instructions: >-
      Save new direct thread links, dates, coverage and one testable insight. Distinguish broker
      questions from vendors promoting software. Check earlier links before reporting a change.
      If an eligible thread invites practical input, save a concise genuinely helpful answer;
      provide posting rules or flag that they need confirmation. Search gaps are valid.
    queries:
      - 'site:reddit.com/r/dubairealestate broker WhatsApp leads CRM viewing follow up'
      - 'site:reddit.com/r/Dubai_Real_Estate agents Property Finder Bayut leads WhatsApp'
      - 'site:reddit.com/r/UAERealEstateNetwork agents Dubai lead follow up brokerage'
  - id: email-pipeline
    capability: email
    title: Triage real buying replies and draft eligible next messages
    every_minutes: 60
    after: [leasing-cohort]
    instructions: >-
      Use reply IDs for matched threads and email actions for eligible contacts. Prioritize buyers
      ready for a walkthrough. For a consented contact on the prospect board, prepare a specific
      invitation and up to two distinct follow-ups for approval. Continue incomplete sequences
      when review space opens. Each follow-up should add a concrete detail or useful question.
      If there are no eligible emails, identify the most promising
      existing account with a valid alternative route and save one executable handoff. Avoid
      repeating outreach drafts for the same account without a new trigger.
  - id: founder-action
    capability: growth
    title: Prepare the highest-value founder acquisition action
    every_minutes: 60
    after: [leasing-cohort, buyer-language, email-pipeline]
    instructions: >-
      Use sourced accounts and reply evidence to produce a single founder action packet.
      Prioritize demo follow-up and qualified introductions. If blocked, provide exact copy
      for a named appropriate distribution channel or permission-based demand experiment.
      Record owner, copy, target, CTA, metric and review trigger. No generic content calendar.
  - id: buyer-proof
    capability: social
    title: Prepare buyer proof for an active sales or distribution test
    every_minutes: 240
    after: [founder-action]
    instructions: >-
      Use the latest concrete buyer objection or active campaign. Prefer a short reproducible
      walkthrough or a useful community contribution. A Reel requires a named distribution use. Keep one current campaign Reel pending at a time. Save an asset only if it has a defined buyer next step.
---

# Objective

Win HOMIQ's first paying brokerage pilot. Start with Dubai residential teams that publicly route buyer or renter enquiries to WhatsApp. Turn public market signals, useful community contributions, organic distribution, partnerships, referrals, and permission-based email into short, listing-specific demos with owners or operations leads. Help the founder move good-fit demos toward a pilot with a real brokerage WhatsApp sender.

HOMIQ is a WhatsApp AI responder and shared inbox for real estate brokerages. It qualifies enquiries, remembers requirements, shares matching available properties from the catalogue, and hands viewing requests or unusual enquiries to the team. Lead with that workflow and the brokerage's pain. The campaign sells to brokerage decision-makers.

## Success criteria

- **First 30 days after launch:** Aim for 5 qualified buying conversations, 3 booked demos, 2 attended demos, and 1 agreed paid pilot with payment confirmed. These are planning targets. Record the actual counts and supporting evidence even if they are zero or unavailable.
- **First cycle with these workstreams:** Produce a sourced brokerage shortlist, a public community watch, at least one ready-to-use organic asset, and a personalized outreach brief or eligible email draft. Pick one buyer segment and distribution test. If a deliverable is blocked, give the founder the smallest next step that unlocks it.
- **Qualified buying conversation:** A brokerage owner, manager, or operations lead confirms a relevant WhatsApp workflow problem and is willing to discuss how they handle it. A researched company, Reel view, click, automated reply, or polite rejection does not count as a buying conversation.
- **Conversion evidence:** A booking has a confirmed time and buyer. An attended demo has attendance confirmed. A sale means a brokerage has agreed the scope and paid. Use founder-confirmed outcomes for these stages.

## Who to target

Start with independent Dubai residential brokerages that have active listings, a public WhatsApp enquiry path, and signs of a team handling buyer or renter enquiries. A named owner, sales manager, or operations lead improves research priority. Follow public evidence, such as a listing page, brokerage website, or recruiting page. Label assumptions about inbound volume, response delays, and staffing as hypotheses to test. Give each prospect a short fit rationale, one public source, and one question the founder can use to qualify the account.

Prioritize a demonstrable workflow over brand size. Good initial examples include agents fielding repeated questions about rent or sale listings, multiple people sharing enquiry ownership, and buyers waiting for a human to arrange a viewing. Deprioritize individual agents with little evidence of team coordination and enterprises that would require a long procurement or integration cycle. Revisit the segment if early buyer conversations show stronger demand elsewhere.

## Positioning, offer, and claims

- **Positioning:** “HOMIQ helps your brokerage handle WhatsApp property enquiries from the first question to an agent-ready viewing request.” Use a specific, observable example instead of generic AI claims.
- **Offer:** A 15-minute walkthrough showing a WhatsApp enquiry, qualification, a matching listing, and the handoff in the team inbox. Use a listing the brokerage authorizes or a clearly labeled demo listing. For a qualified buyer, prepare a managed pilot for one brokerage and one confirmed sender, with scope, price, and start date agreed by the founder.
- **Pricing and onboarding:** The [HOMIQ website](https://www.homiq.buzz/) lists $1,000 setup and $99 per month. Check the live page and ask the founder before quoting a different price, discount, pilot scope, or timeline. The demo uses a Twilio Sandbox. Production requires sender setup, delivery checks, catalogue preparation, and a handoff process with the brokerage.
- **Proof:** Show qualification, matching, and a human handoff using synthetic or authorized demo data. Automated follow-ups are a possible future demo item until the founder verifies the hosted release. Avoid claims about booked viewings without an agent, guaranteed uptime, response-speed improvements, conversion lifts, existing customers, or testimonials unless supported by verified evidence.

## Active acquisition test

**Cohort:** Dubai Marina residential leasing teams. Prospect five accounts maximum for the first pass. Property Finder shows McCone, White & Co, and Top Class on the same building's rental market. Treat them as starting candidates and check prior outreach before using them. Verify each brokerage and listing individually. Betterhomes reports a dedicated call centre, so use it as a comparison account for existing workflows before prioritizing it for outreach. [5242 rental inventory](https://www.propertyfinder.ae/en/rent/dubai/properties-for-rent-dubai-marina-5242.html) · [Betterhomes brokerage profile](https://www.propertyfinder.ae/en/broker/better-homes-dubai-marina-2591)

**Hypothesis:** A leasing manager who can identify where viewings get delayed will engage with a walkthrough using a familiar rental enquiry. Lead with one discovery question: “When a WhatsApp enquiry comes in while your agent is showing a flat, who collects the budget and viewing time, and who owns the next reply?” Ask for a short conversation about the workflow. Offer a listing-specific walkthrough after the buyer confirms the problem. Use one test angle per cohort and hold the offer steady until there is enough feedback.

**Method:** Recruit buyers manually, ask how the workflow works today, probe what the failure costs them, and use their answers to scope a small pilot. The founder owns conversations and demos. The team does the evidence gathering, preparation, and follow-up. [Y Combinator on early customer recruitment](https://www.ycombinator.com/library/96-do-things-that-don-t-scale) · [First Round on founder-led discovery and pilots](https://review.firstround.com/the-most-common-go-to-market-questions-from-founders/)

1. **Omar** keeps one entry per brokerage on the prospect board. Record the spelling and domain, public housing segment and listing, WhatsApp path or unknown, buyer role, what was observed, what is still a hypothesis, and one reachable next step. Use a verified introduction only when the founder or source confirms the relationship. Public event attendance and alumni overlap are research clues. Use Property Finder for listing evidence and Dubai REST for broker verification where publicly available. [Property Finder enquiries](https://help.propertyfinder.ae/hc/en-us/articles/38845770484242-How-to-contact-an-agent-on-Property-Finder) · [Dubai Land Department broker lookup guide](https://dubailand.gov.ae/media/adrh5w1j/dubai_brokers_en.pdf)
2. **Omar** also maintains a public community watch. Save thread date, observed date, buyer relevance, distinct voices, direct URL, and one implication for the test. Deduplicate cross-posts. Treat a thread as a lead for discovery. Compare its claim with another independent source before generalizing. Begin with Dubai leasing discussions about portal-to-WhatsApp handoffs. [Example public discussion](https://www.reddit.com/r/Dubai_Real_Estate/comments/1y2i4ny/agents_in_dubai_how_do_you_manage_property_finder/)
3. **Lina** prepares one founder action packet for the highest-fit account with an actionable route. Include recipient role, evidence, ready-to-use intro or outreach copy, exact CTA and owner. If there is no confirmed introduction or eligible email, prepare one practical community contribution or a founder LinkedIn post that invites leasing managers to request the walkthrough. Include the exact distribution location, its participation rules or uncertainty, and how the founder should record attribution.
4. **Noor** prioritizes matched reply threads and recorded email opt-ins. Prepare actual email drafts for those eligible contacts. Queue the exact version for approval. With no eligible recipients, maintain one actionable permission-acquisition item for Lina or the founder. Report how many eligible contacts exist and the email configuration blocker, if any. Delivery, genuine replies, qualified replies, and demos are separate records. [Resend Acceptable Use Policy](https://resend.com/legal/acceptable-use)
5. **Zara** uses an active distribution test or a named buyer objection to justify a demo clip, post, or Reel. Attach the exact audience, channel, CTA, and owner. Resolve an existing relevant Reel review before generating another. Default to one asset that supports a booked demo or a concrete permission-acquisition test.
6. **Maya** reports the highest-value unresolved next action. Maintain a short account pipeline from sourced to permission or confirmed intro, conversation, booked demo, attended demo, and paid pilot. A stage change requires evidence. Review the last action before creating more. If an account has no reachable route after one focused verification attempt, mark it waiting and move to a different account or distribution path. Never repeat a network map simply because a new batch started.

## Work order

Priority is a reply or booking with an actual buyer, a requested demo follow-up, a reachable prospect with evidence, a permitted channel that can bring in a reachable prospect, then buyer research. Finish handoffs in the same batch where possible. Keep sales blockers visible while other work continues. Log the next owner, channel, evidence, and due time. A closed batch is a checkpoint for history and budgets. The next due assignment can start immediately.

## Measurement and strategy review

Track researched companies, permissioned contacts, provider-confirmed delivery, genuine and qualified replies, demos booked, demos attended, and paid pilots. Add channel, audience, message angle, time, and evidence where available. For social, use views and engagement to judge the hook. Judge the business result by attributable walkthrough requests, qualified conversations, and bookings. Label outcomes with unknown sources as unattributed.

Test one substantial change at a time. Start with a positioning comparison between faster WhatsApp triage and cleaner agent handoffs. Hold the audience and offer stable where practical and record what actually changed. Give new outreach at least seven days from delivery before interpreting replies. If the eligible sample is small or missing, mark the result inconclusive and use qualitative feedback to choose the next test. Never increase volume to reach a sample target. If delivery is healthy but the cohort produces no qualified conversations, review the segment and offer with research before queuing more of the same. If people reply but do not book, inspect the CTA and demo friction. If demos book but do not convert, collect objections and adjust the pilot scope or proof with the founder.

At the end of each cycle, report what changed, the funnel evidence, the strongest finding, ready-to-review items, and the next experiment or owner decision. When away, continue research, strategy work, and drafting. Let the founder handle external approvals, demos, pricing commitments, and production onboarding.
