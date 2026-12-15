# Releasing kicad-agent

## Pre-release (every version)

- [ ] Bump version in: `src/kicad_agent_mcp/tools.py` VERSION,
      `plugin.json`, `.claude-plugin/plugin.json`,
      `.codex-plugin/plugin.json`, `package.json`, `pyproject.toml`,
      `kicad_plugin/metadata.json`
- [ ] Sync counts (tools/toolsets/skills/tests) in: README
      (headline, quickstart, verify, layout), manifest
      `description` **and** `interface.longDescription` ×3, PCM
      `description_full`, workflow skill, docs/ARCHITECTURE/RESEARCH
      if numbers appear
- [ ] `python3 scripts/gen_tools_doc.py`; CHANGELOG entry (newest
      on top, honest verification notes)
- [ ] Full tests green; clean-room unzip → tests + `list-tools` +
      `doctor`
- [ ] `npm pack --dry-run` — no `__pycache__`/`.pyc`/`.bak`
- [ ] Build zip (exclude `.git`, `__pycache__`, `*.bak`, `*.tgz`);
      record SHA-256 + size; secrets/personal-path grep clean; all
      JSON manifests parse
- [ ] Git commit + tag `vX.Y.Z`

## GitHub

- [ ] Create public repo (confirm name/org); description + topics;
      enable Issues
- [ ] `git remote add origin … && git push -u origin main --tags`
- [ ] Push tag `vX.Y.Z` — release.yml auto-builds zip + tarball +
      SHA256SUMS and creates the GitHub Release; verify it, then
      edit notes with current counts

## npx (no npm publish — by design)

- [ ] Verify from GitHub: `npx -y github:santanu-p/kicad-agent list-tools`
      = 143 (package.json `bin` makes this work without the registry)
- [ ] Verify tarball route: `npm pack` then
      `npx --yes --package ./kicad-agent-mcp-<version>.tgz kicad-agent-mcp list-tools`
- [ ] Replace `santanu-p` in README Option C with the real owner

## PyPI

- [ ] `[project.urls]` + classifiers/authors in `pyproject.toml`;
      SPDX license form
- [ ] `python -m build`; `twine check dist/*`; TestPyPI dry run;
      `twine upload`
- [ ] Verify `pipx install kicad-agent-mcp && kicad-agent-mcp list-tools`
      (pip ships server only; skills/agents come from zip/repo)

## Post-publish patch release

- [ ] Real `repository`/`homepage`/`bugs` in `package.json`, all
      plugin manifests, PCM metadata (real homepage + identifier)
- [ ] Bump patch, re-run pre-release list, re-zip, update assets

## KiCad PCM

- [ ] PCM zip with correct structure + icon; `download_url` to the
      GitHub release asset; `download_sha256`/`download_size`
- [ ] Submit PR to the KiCad PCM content repository; document
      manual-install fallback

## Versioning

Tool removal/rename or spec-format break = major. New tools/skills
= minor. Fixes/docs = patch.


## Repository settings (one-time, after creating the public repo)

- [ ] Replace `santanu-p` everywhere: README badges + Option C,
      .github/CODEOWNERS, .github/ISSUE_TEMPLATE/config.yml,
      .github/FUNDING.yml, SECURITY.md reporting link, plugin
      manifests + package.json `repository`/`homepage`/`bugs`
- [ ] Settings → General: enable Issues + Discussions; disable Wiki
      (docs live in repo); enable "Automatically delete head branches"
- [ ] Settings → Branches → protect `main`: require PR, require
      status checks (CI test matrix, docs-and-packaging, PR checks,
      CodeQL), require conversation resolution, no force-push
- [ ] Settings → Actions: workflow permissions = read-only default
      (release workflow requests contents:write explicitly)
- [ ] Settings → Code security: enable Dependabot alerts + security
      updates, secret scanning + push protection, private
      vulnerability reporting
- [ ] Labels: bug, enhancement, question, documentation, good first
      issue, help wanted, wontfix, duplicate, invalid
- [ ] About: description + topics from the release kit; website =
      repo README; check "Releases" / "Packages" as desired
- [ ] Verify `npx -y github:santanu-p/kicad-agent list-tools` = 143
      from a clean machine (no npm publish needed)
