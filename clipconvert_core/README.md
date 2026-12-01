# Embedded ClipConvert engine

This package vendors the ClipConvert application from `customerservice-prog/converter`, including its November 30, 2026 Facebook error handling and confirmed-save download receipt fixes.

Shorts Factory runs it in the same Python process and Railway service at `/clipconvert/`. `clipconvert_integration.py` applies the studio login, scopes assets/API links/cookies, and explicitly starts and stops its application lifespan. This is not a link to the former standalone Railway deployment.

Integration changes to the engine are limited to relative package imports, `CLIPCONVERT_*` configuration, the separate `sf_cc_session` cookie, and lifecycle-controlled maintenance. Media and job state live under `DATA_DIR/clipconvert`; this directory is outside the studio's 20-character project namespace.

After updating the vendored engine, preserve these integration changes and run the converter isolation and confirmed-save tests.
