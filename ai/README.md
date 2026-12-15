# Attritect.Python AI kit

Rules and recipes that let an AI coding assistant (Claude Code, Cursor, GitHub Copilot, Windsurf, Codex, Gemini)
write Attritect.Python pages the right way, without reading the engine's source first.

| File | For |
|---|---|
| `kit/AGENTS.md` | The rules, the marker reference, event recipes, a test pattern and the CRUDxxx fixes. Most AI tools read it. |
| `kit/CLAUDE.md` | Claude Code: imports `AGENTS.md` |

Copy both files to your project's root. If the project already has an `AGENTS.md` or `CLAUDE.md`, merge instead of
overwriting. When a marker, event or rule of the engine changes, update `AGENTS.md` in the same change.

This is the Python counterpart of the Attritect AI kit for .NET (https://github.com/khaledkamara/Attritect/tree/main/ai),
the TypeScript kit (https://github.com/khaledkamara/Attritect.TypeScript/tree/main/ai) and the PHP kit
(https://github.com/khaledkamara/Attritect.PHP/tree/main/ai).
