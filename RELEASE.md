# How to release a new version

1. **Update version in `setup.cfg`**
   ```
   version = 0.2.0
   ```

2. **Add entry to `debian/changelog`** (prepend a new block at the top):
   ```
   iphone-mount (0.2.0-1) jammy; urgency=low

     * Your change description here.

    -- iphone-mount contributors <iphone-mount@localhost>  Wed, 25 Feb 2026 12:00:00 +0000
   ```
   Or use the tool: `dch -v 0.2.0-1 "Your change description"`

3. **Build the .deb**
   ```
   ./build-deb.sh
   ```
   Output: `dist/iphone-mount_0.2.0-1_all.deb`

4. **Install / test**
   ```
   sudo apt install ./dist/iphone-mount_0.2.0-1_all.deb
   ```

5. **Commit, tag and push**
   ```
   git add setup.cfg debian/changelog
   git commit -m "Release v0.2.0"
   git tag v0.2.0
   git push && git push --tags
   ```

6. **Publish GitHub release with .deb attached**
   ```
   gh release create v0.2.0 dist/iphone-mount_0.2.0-1_all.deb \
       --title "iphone-mount v0.2.0" \
       --notes "Your release notes"
   ```

---

**Version number rules:**
- `0.2.0` — upstream version (must match in both `setup.cfg` and `debian/changelog`)
- `-1` — Debian revision: reset to `-1` for each new upstream version, increment to `-2` for packaging-only fixes
