# DRAFT — Privacy Statement (Arene Docking)

**DRAFT — needs lawyer review. Not legal advice.** Items in [square brackets] are placeholders to be completed by counsel.

Version: draft-2026-12-25

This statement explains what information Arene Docking (the "Software") processes and what, if anything, leaves your computers. It is provided by [Vendor legal entity name] ("Vendor").

## 1. Your research data stays with you

The Software runs on computers you control. Proteins, ligands, binding-site settings, docking runs, results, notes and exports are stored in the install's project folders on those computers. The Software does not send this data to Vendor.

## 2. Accounts on your install

If your install uses sign-in (API keys, or single sign-on on Enterprise), the Software stores user names, email addresses, roles, project access and an audit trail locally, on your install, so that it can control access and keep records. Vendor does not receive this information.

## 3. What the Software can send, and when

The Software makes no network connections to Vendor unless one of the following applies:

- **Update check (only when you click "Check for updates").** The Software sends one request to the version-manifest address your administrator configured, to read the latest version number. The request contains no project data, no user data and no license details; like any web request, it reveals your network's IP address and the Software's version to the server that answers. Nothing is downloaded or installed automatically.
- **Crash reports (off unless an administrator turns them on; separate from problem reports above).** When enabled, an error in the app produces a report with: app version, edition, error type and message, a technical stack trace, the app page where it happened (without query parameters), browser type and the time. Before sending, email addresses, keys and tokens, user folder names and IP addresses are removed. Settings › Crash reporting shows the exact report that would be sent. Unlike a problem report, an automatic crash report does **not** replace your compound names with tokens, so an error message could still include a name that was on screen; if that is a concern, leave crash reporting off and use "Report a problem" instead, which does.
- **Problem reports (only when you press "Report this problem", and only after you have seen the whole report).** The report contains: the error code and its reference, the app version and update channel, the edition, facts about the computer (operating system, processor count, memory, free disk space, whether it is running under WSL, whether a GPU driver is present), what you typed into the form, the email address you chose to give (or none), and the last few hundred lines of the application log. Before anything is sent, three things happen to that text. Email addresses, keys, tokens, user folder names, IP addresses and query strings are removed. Chemical structures are removed, both where they are labelled and where they have been pasted in loose. And the names your install uses for its compounds, receptors and projects are replaced by tokens such as `<ligand-1>`, so the log can be read by us without naming your molecules; the list matching your names to those tokens is shown to you and stays on your computer. The licence key is never sent; a one-way fingerprint of it is, so that a report can be matched to a customer. **No structure, SMILES, result file or compound name is sent** unless you tick "Attach this job's input files", which is off every time. Pressing "Show exactly what will be sent" displays the complete report before you send it, and "Save to a file instead" produces the same report as a file you can review and email yourself.
- **License validation.** [To be confirmed with the licensing team: whether and when license activation or validation contacts a Vendor server, and what it sends.]
- **Data you choose to send.** For example, a diagnostics bundle you attach to a support request, or results you push to an electronic lab notebook you configured. Those transfers happen only when you start them.

Downloading public structures (for example from the RCSB Protein Data Bank) or using other third-party services you configure is a direct connection from your install to that service, governed by that service's terms.

## 4. Cookies and tracking

The Software uses browser storage only to keep you signed in and to remember interface preferences on your computer. It does not use advertising or analytics trackers.

## 5. Retention and deletion

Data on your install is kept until you delete it.

Problem reports received by Vendor are kept for **180 days** and then deleted automatically, with no archive and no second copy; they are used only to diagnose and fix defects, and are never used to train anything or shared with anyone outside Vendor. [Counsel: this is enforced by a storage lifecycle rule, not by a procedure — the number here and the number deployed are checked against each other.] Crash reports are kept for [retention period]. [Confirm.]

If you want a report deleted before then, quote its ticket number (it appears in the app when the report is sent, and in any reply) to the contact below.

## 6. Your rights and contact

Depending on where you are, you may have rights to access, correct or delete personal information Vendor holds about you. Contact: [privacy contact email / address]. [Counsel to add GDPR/UK GDPR controller/processor roles, legal bases, international transfers, and CCPA language as applicable.]

## 7. Changes

If this statement changes, the Software will show the new version and ask you to read it again.
