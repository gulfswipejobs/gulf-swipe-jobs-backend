# Gulf Swipe Jobs backend

Plain Python script, no AI, no Muse credits, $0.
Fetches verified employer ATS feeds (keyless) + optional JSearch,
cleans (confidential/fee/old out), categorizes, Trust Score,
writes jobs.json. App reads jobs.json from free hosting
(GitHub Pages / raw file).

First live run 2026-12-23: 915 Gulf jobs, 0 source errors,
employer feeds only (JSearch key not yet wired).
Hotel Front Office 75, F&B 106, Kitchen 81, Housekeeping 46,
Sales 41, Admin 26. Customer Support 4 + Teacher 4 are thin
here by design; JSearch fills those.

To go live:
1. Create free GitHub account + repo, push this folder.
2. Add JSEARCH_API_KEY repo secret (from OpenWeb Ninja dashboard).
3. Enable Actions + Pages. Cron runs 00:00/08:00/16:00 Dubai.
Note: restrict JSearch spend to midnight run before enabling
the extra crons, or accept 3x quota use (6 queries x 3 x 30 = 540
> 200 free). Employer feeds alone can refresh 3x/day free.
