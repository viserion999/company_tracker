# Limitations

1. **It only runs while the laptop is on, awake and online.**
   It starts by itself at boot, but it pauses while the laptop sleeps. When it starts again it catches up on mail from the last 2 days only. If the laptop was off longer, start it once with a backfill, e.g. `python3 -m tracker.main --backfill 7`. It skips mails it has already processed.

2. **It only reads mail with the Gmail label "From IIITH MAIL"** (in the mail account).
   That label is applied by a Gmail filter to everything from `@iiit.ac.in` and its subdomains. Mail the filter doesn't label, such as a job portal's, is skipped. To include a sender, add it to that Gmail filter; the tracker needs no change. If the filter is ever deleted or broken, the tracker sees no new mail.
   Google's "read email" permission covers the whole mailbox, since Gmail has no per-label permission. The tracker only ever searches this label.

3. **The AI can misread a mail.**
   - If **For Mtech** isn't ticked on a row, that company gets **no calendar events**. Check new rows.
   - If all 3 Gemini keys hit their free daily limit, it falls back to simpler rule-based reading, which is less accurate. With normal college mail volume this is unlikely.

4. **Changes only flow from Notion to Calendar.**
   If you move or edit an event in Google Calendar, Notion isn't updated. Change dates in **Notion**.

5. **Calendar events are only created for upcoming dates.**
   - Dates that have already passed when the tracker first sees them never create new events.
   - Events that pass are renamed **✅ …** and greyed out, not deleted. They are tracked for 14 days.
   - If you delete an event yourself, it stays deleted until its date changes in Notion.

6. **The calendar can lag Notion by up to 5 minutes.**
   Gmail is checked every 60 seconds. The calendar and the Stage column follow Notion every 5 minutes, and immediately after a new mail is written.

7. **Stage changes and the Updated Date column.**
   - A Stage you set by hand in Notion stays until the dates move the company to a new stage.
   - Each automatic Stage change also updates that row's **Updated Date**.

8. **Google sign-in.**
   - The Google Cloud app is in production, so the sign-in doesn't expire every 7 days.
   - If you revoke access or change your Google password, delete `secrets/token_*.json` and sign in again. See [run_instruction.md](run_instruction.md).
   - Google shows a "Google hasn't verified this app" warning at sign-in. This is expected for a personal app.

9. **Python 3.10.**
   Google's libraries warn that they will stop supporting it. It works now. If something breaks after an update, moving to Python 3.11+ fixes it.

10. **Cost: everything is free.**
    The Gmail, Calendar and Notion APIs and the Gemini free tier are all used well below their limits. No paid service is used.
