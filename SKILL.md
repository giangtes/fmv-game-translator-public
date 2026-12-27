---
name: fmv-game-translator
description: Localize FMV and story games, and translate novels (.txt/.epub), into Vietnamese. Use when translating a novel or web novel from Chinese, Japanese, Korean or English, translating game subtitle files (.srt/.vtt/.ass, Chinese, Japanese or machine-translated English), patching a Unity IL2CPP + YooAsset game (bundles, data CSVs, prefab UI, fonts, code strings) or a game that keeps its text in SQLite databases, reviewing a game translation (address forms, choices, clipped UI), or answering plot questions from a localized game's data. Not for general document translation.
metadata:
  version: 3.5.0
---

# FMV Game Translator

Vietnamese localization for FMV and story games, built across four shipped games. Tools are in `scripts/` (Python, `--help` on each), style guides in `references/styles/`, per-game examples in `examples/`. The user's game folder and work data live outside the repo; the repo holds tools and reviewed wording only.

## Pick the lane

| Situation | Lane |
|---|---|
| Game ships readable subtitle files | `scripts/translate_fmv_srt.py` pipeline: README.md, sections "Hướng dẫn chạy nhanh" and "Mù bối cảnh" |
| Unity game with YooAsset bundles and IL2CPP (subtitles, tables and UI inside bundles) | [references/unity-yooasset-localization.md](references/unity-yooasset-localization.md): read it whole before the first command |
| Game keeps its text in plain SQLite files it downloads to the user profile (one column per language) | [references/sqlite-mdb-localization.md](references/sqlite-mdb-localization.md): finish its probe steps before translating |
| Novel or web novel (.txt, .epub, a folder of chapters) | `scripts/novel_translate.py`: README.md, section "Dịch tiểu thuyết". Have the user correct the glossary draft and read chapters 1-3 before running the whole book |
| Review, fix wording, or answer story questions for a localized game | The game's own reference; for YooAsset games, section "Bài học" |

## Guardrails

- **Locate by sight.** Before translating, ask the user to read one line that is on screen, then find that line in the extracted data. A game can ship lookalike files it never displays.
- **Pristine source.** Every patch rebuilds from the original backup and includes all finished work; patch, never hand-edit files inside the game folder. Back up an original before the first change to it.
- **Game closed.** Patch only when the game process is not running; launch it afterwards and read its log for exceptions.
- **Dry run first.** Run the patch in dry-run mode and read its errors before applying; an "expects … found …" error means the source changed, so update the reviewed wording rather than loosening the check.
- **Reviewed wording.** Human-reviewed lines go into `examples/<game>_*wording*.json`, keyed by the Chinese source they replace, so a game update stops the patch instead of overwriting a different line.
- **Speaker evidence.** FMV video is often encrypted, so speakers come from story context. When a line's speaker is uncertain, pick the address form that is right for every candidate and tell the user which line you inferred. `scripts/vi_address_lint.py` flags kinship and stranger address pairs that clash within an exchange; on a finished game, `--benchmark` scores it against the reviewed wording. After drafting a chapter with `story_translate.py`, run `scripts/speaker_check.py` on its speaker labels: fill `relationships` rows for the largest missing pairs before translating on, and send its address flags back through `--review`.
- **Parallel chapters.** Keep story order inside a chapter. Once every chapter has its bible and `relationships` rows, run the chapters as parallel `story_translate.py` workers: they share translation memory under a file lock. Tell the user the expected run time before starting.
- **Independent review.** Reviewer notes are evidence; check each against the source before applying it. For a reviewer in a web chat (Gemini), keep packs at or under 70k characters (`review_pack.py --max-chars 70000`) and tell it to cite line ids without quoting source text, which keeps it under the content filter. Before a chapter with violent or sexual scenes, ask the user which reviewer to use, because web chats refuse or cut off those scenes.
- **Gameplay changes.** Changing points, unlock conditions or rewards is separate from translation, and only happens when the user asks. Prove the mechanism first from the game log and the class and method names in `global-metadata.dat`, then patch a copy, and tell the user what is still unverified in game.
- **Spoilers.** Answer plot questions from the game's own tables and subtitles, warn before revealing later chapters, and say which file the answer came from.
- **Repo hygiene.** Game data, caches, credentials and work folders stay out of commits; reviewed wording JSON keeps its existing formatting so diffs show only real changes.

## Done means

The patch applied with no errors, the game launched to its main menu with no new exceptions in its log, the installed files match the patched copies byte for byte (staged bundles, or the checksums recorded for patched databases), and the user knows what was changed and what is still unverified on screen.
