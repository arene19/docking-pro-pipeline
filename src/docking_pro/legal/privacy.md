# DRAFT — Privacy Statement (Arene Docking)

**DRAFT — needs lawyer review. Not legal advice.** Items in [square brackets] are placeholders to be completed by counsel.

Version: draft-2026-12-06

This statement explains what information Arene Docking (the "Software") processes and what, if anything, leaves your computers. It is provided by [Vendor legal entity name] ("Vendor").

## 1. Your research data stays with you

The Software runs on computers you control. Proteins, ligands, binding-site settings, docking runs, results, notes and exports are stored in the install's project folders on those computers. The Software does not send this data to Vendor.

## 2. Accounts on your install

If your install uses sign-in (API keys, or single sign-on on Enterprise), the Software stores user names, email addresses, roles, project access and an audit trail locally, on your install, so that it can control access and keep records. Vendor does not receive this information.

## 3. What the Software can send, and when

The Software makes no network connections to Vendor unless one of the following applies:

- **Update check (only when you click "Check for updates").** The Software sends one request to the version-manifest address your administrator configured, to read the latest version number. The request contains no project data, no user data and no license details; like any web request, it reveals your network's IP address and the Software's version to the server that answers. Nothing is downloaded or installed automatically.
- **Crash reports (off unless an administrator turns them on).** When enabled, an error in the app produces a report with: app version, edition, error type and message, a technical stack trace, the app page where it happened (without query parameters), browser type and the time. Before sending, email addresses, keys and tokens, user folder names and IP addresses are removed. Settings › Crash reporting shows the exact report that would be sent. Error messages could still include names that appear on screen (for example a ligand name); if that is a concern, leave crash reporting off.
- **License validation.** [To be confirmed with the licensing team: whether and when license activation or validation contacts a Vendor server, and what it sends.]
- **Data you choose to send.** For example, a diagnostics bundle you attach to a support request, or results you push to an electronic lab notebook you configured. Those transfers happen only when you start them.

Downloading public structures (for example from the RCSB Protein Data Bank) or using other third-party services you configure is a direct connection from your install to that service, governed by that service's terms.

## 4. Cookies and tracking

The Software uses browser storage only to keep you signed in and to remember interface preferences on your computer. It does not use advertising or analytics trackers.

## 5. Retention and deletion

Data on your install is kept until you delete it. Crash reports received by Vendor are kept for [retention period] and used only to fix defects. [Confirm.]

## 6. Your rights and contact

Depending on where you are, you may have rights to access, correct or delete personal information Vendor holds about you. Contact: [privacy contact email / address]. [Counsel to add GDPR/UK GDPR controller/processor roles, legal bases, international transfers, and CCPA language as applicable.]

## 7. Changes

If this statement changes, the Software will show the new version and ask you to read it again.
