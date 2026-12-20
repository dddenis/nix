# General

- use conventional commits
- commit directly on master
- fold fixes to your own recent commits into the commit they fix; history may be rewritten and pushed with `--force-with-lease`
- do not add comments to code or config files
- do not add test files unless they test an important security feature
- this repo is public: commit messages describe only the diff, never whether secrets are still valid, how keys relate, or where they were exposed
- say so before running anything that raises a Touch ID, 1Password, SSH or Keychain prompt (`op`, `sops`, SSH to abra, Chrome for Testing)
- never print secret values; personal secrets go in sops or Bitwarden, never in 1Password
