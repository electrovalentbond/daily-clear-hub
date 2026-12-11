# Hub maintenance updates

When publishing changes to a Hub-managed game, include the AUTO-MAS 「开始更新」 path in the delivery. Verify that it can install and sync the intended component from `origin/main`. For a changed adapter with its own `interface.json`, advance the adapter version when shipping the change. For an upstream upgrade, verify the installer's pinned version, download details, and compatibility patches.

Before reporting the update as available, run the relevant maintenance tests and verify the published version on `origin/main`. Give the user the applicable 「开始更新」 selection in the update instructions. The Hub-maintained game path fast-forwards `main` and reinstalls the selected game.
