# Research and test evidence

For v0.5.0, [release-hosts.json](20261217-v050-5cea2b9b/release-hosts.json) records the public connector and asset hashes. The earlier [acceptance.json](20261217-v050-5cea2b9b/acceptance.json) describes the development bundle used for the longer research case. Packaging metadata changed between builds. The Skill and analytics code are the same.

Each dated folder records a specific run. Check the source revision, data class,
provider availability and test scope before using a result. A historical run
cannot establish that a later build passes.

## Privacy of archived runs

For publication, 48 XML and JSON records from October 2026 have been
de-identified. `[WORKSPACE]` and `[USER_HOME]` replace local directory prefixes.
`[HOST]` replaces the test computer name. The remaining path suffixes, test
outcomes, assertions, dates and research values are preserved.

These substitutions change the bytes of the affected files. Digests recorded
for the original artifacts describe the files as captured at the time.
They cannot verify the edited copies. Use the Git blob IDs at the release
revision to identify the published copies. The December 2026 acceptance
records were left unchanged by this privacy edit.


The 0.5.0 transcripts in this tree omit temporary workspace locations. The original public release remains versioned. No measured outcomes have been changed.
