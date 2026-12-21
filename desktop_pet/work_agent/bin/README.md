# Bundled Feishu CLI

- `lark-cli.exe` — official `@larksuite/cli` version **1.0.100**, copied from the local DSH profile package for standalone distribution.
- `LARK_CLI_LICENSE.txt` — the package's MIT license.
- Source package: `@larksuite/cli` (`lark-cli --version` reports `lark-cli version 1.0.100`).

The desktop pet runs this binary with its own `USERPROFILE` (`desktop_pet/runtime/lark-cli-home`) so it does not read DSH's `~/.lark-cli` config or login state.
