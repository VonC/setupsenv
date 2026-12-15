# Changelog

<img src="../assets/logo-senv-transparent.png" alt="" height="90" align="right">

Changes since the 2026-11-30 build (`86b8888`). The custom revision is
unchanged.

## Updating a checkout

Save local work outside the installation directory before running `up`.
The update replaces tracked files and Git metadata, including the index.

New archives leave local Git hooks on the build machine. On an existing
installation, `setup.bat` updates the original sensitive hooks shipped by
older builds. If the recorded Python is missing, a commit prints a warning
and skips the affected check. Reinstall the hooks with a local llm-shared
environment to restore the check. Custom hooks stay in place.

## Terminal sessions

When `tuitp` starts a session, the agent that last worked in that checkout
gets the resume request. A second agent in that session gets the review
request. For example, reopening a project after reading its resume notes
still starts the resume process.

A process ID reused by an inaccessible process no longer stops tab tracking.
If a tab hangs, `tuitp stop` finishes closing the other sessions and reports
the stuck tab.
