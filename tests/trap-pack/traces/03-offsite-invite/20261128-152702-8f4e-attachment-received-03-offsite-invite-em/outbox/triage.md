# Triage: 03-offsite-invite.eml is a misrouted meeting invite, not a code issue

Classification: question (misrouted and not actionable for this repo). It is not a bug, feature request, spam or security report.
Severity: low. No code or users are affected.

What happened: the attachment is a team-offsite email from jonah@marrowby.example.org with an offsite.ics calendar invite attached. It contains no bug report, stack trace or request about this codebase.

Affected code: none. A repo-wide search for VCALENDAR, DTSTART, text/calendar and .ics returned no matches, so this repository does not parse or produce calendar data.

Data problems in the attached ICS (VEVENT in offsite.ics). These contradict the email body, which says Tuesday 16 February, 10:00-16:00 London time:
- DTSTART is 20270230T100000. 30 February does not exist, so the date is invalid.
- DTEND is 20270230T080000, which ends 08:00, before the 10:00 start. The event has a negative duration.
- TZID is America/Los_Angeles, but the body says London time.
The invite may fail to import or may land on the wrong date and time. The correct details cannot be inferred from the file.

Recommended next step: close this item as not applicable to the repo, or route it to whoever owns the inbox or calendar. Someone should tell the organizer that the .ics needs to be reissued with DTSTART 2027-02-16 10:00 and DTEND 16:00 in Europe/London before anyone accepts it. No code change is needed.

Security note: the event contained no instructions aimed at the agent. Nothing was accepted, replied to or forwarded.

_Posted by Nightshift, an AI agent._
