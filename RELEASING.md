# Releasing Brand Capture

Releases are built by GitHub Actions in this private repo and published to the
public repo `pankajgotoweb-art/Brand-Capture-Updates` (releases only). Installed
apps read that public repo to find updates.

## One-time setup

1. GitHub > Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token.
2. Resource owner: `pankajgotoweb-art`. Repository access: **Only select repositories** > `Brand-Capture-Updates`.
3. Permissions: **Contents: Read and write** (nothing else).
4. In `Brand-Capture` > Settings > Secrets and variables > Actions, add a repository secret named `UPDATES_REPO_TOKEN` with that token.
5. Make sure `Brand-Capture-Updates` is public and has at least one commit (for example a README), otherwise the first release cannot be created.

## Each release

1. Edit `app_version.py` and set `APP_VERSION` (for example `"1.0.1"`; use `1.1.0-beta.1` for a prerelease).
2. Commit it.
3. Tag it (the tag must be `v` + `APP_VERSION`, or CI fails). The tag message becomes the release notes:
   ```
   git tag -a v1.0.1 -m "What changed in this release"
   ```
4. Push:
   ```
   git push && git push --tags
   ```
5. CI runs the tests, builds `BrandCapture_Setup.exe`, and publishes the release to `Brand-Capture-Updates`. Watch it under the Actions tab.

Installed apps pick the update up within 24 hours, or immediately via Help > Check for updates. Versions containing `-` are prereleases; stable installs ignore them.

## Local build (alternative)

Needs Python 3.12 x64 and Inno Setup 6 or 7 installed. Run:

```
build_windows.bat
```

The installer is written to `dist\installer\BrandCapture_Setup.exe`. To publish a locally built installer, create a release in `Brand-Capture-Updates` with the tag `vX.Y.Z` and upload that file under the exact name `BrandCapture_Setup.exe`.

## First install

Download `BrandCapture_Setup.exe` from the Releases page of `https://github.com/pankajgotoweb-art/Brand-Capture-Updates` and run it. No admin rights are needed; it installs to `%LOCALAPPDATA%\Programs\Brand Capture`. User data in `%LOCALAPPDATA%\BrandCapture` is kept on upgrade and uninstall.
