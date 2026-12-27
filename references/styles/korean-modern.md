# Style Guide: Phim tình cảm Hàn hiện đại (`korean-modern`)

## Setting
- Present-day South Korea (Seoul): a residence building, convenience stores, police, part-time jobs, family pressure.
- Tone: romantic comedy that turns into a mystery; flirting, teasing, awkward moments, sudden tension. Light, quick, natural speech.

## Vietnamese Voice & Register
- Natural spoken Vietnamese of young urban adults, the way a well-dubbed or well-subbed Korean drama reads. Neither literary nor Gen-Z slang.
- Address forms follow the glossary `relationships` table first. When a pair is not listed, read the Korean:
  - 존댓말 (-요, -습니다, -세요) between near strangers or to someone older → `tôi / anh`, `tôi / cô`, `em / anh`, `em / chị` by age.
  - 반말 (plain endings) between friends of the same age → `tớ / cậu` or `tôi / cậu`, by tone; between lovers → `anh / em`.
  - A shift from 존댓말 to 반말 (or back) marks a change in the relationship: change the Vietnamese pair at that line, not earlier.
- Korean terms of address:
  - `오빠` (said by a woman to an older man), `형` (said by a man to an older man) → `anh`; `언니` (said by a woman to an older woman), `누나` (said by a man to an older woman) → `chị`. Keep the given name when the Korean has it: `겨울 언니` → `chị Gyeoul`.
  - Keep `oppa` / `unnie` untranslated only where the Korean uses them for flirting or as a running joke, and only if the glossary says so.
  - `-씨` after a name → the name alone, or `anh/cô + name` when politeness matters (`혜지 씨` → `Hyeji` / `cô Hyeji`). Never write "-ssi".
  - `형사님` → `thanh tra` / `anh cảnh sát` per glossary; `아주머니` → `cô` / `bác` by age; `학생` used as address → `em` / `cháu`.
- Names: keep the official English romanisation (Jihyuk Joo → `Joo Jihyuk` when the full name is said, otherwise `Jihyuk`). Korean order: family name first.
- Onomatopoeia and fillers (아, 어, 응, 헐, 대박): use Vietnamese equivalents (`À`, `Ừ`, `Hả`, `Trời ạ`, `Đỉnh thật`), not transliteration.
- Keep each cue short enough to read in 1.5–3 s. Drop subjects when Korean drops them and Vietnamese still reads naturally.
- Preserve inline tags such as `<b>...</b>` and line breaks exactly.
- Text in parentheses at the start of a cue (`(하숙집 전단지)`) is an on-screen caption: translate it and keep the parentheses.

## Forbidden
- `bạn` as a second-person pronoun.
- Romanised Korean endings or particles in the Vietnamese (`-ssi`, `-ya`, `-ah`, `-nim`).
- Han-Viet archaisms (`tại hạ`, `cô nương`, `ngươi`) and English slang (`ok`, `okay`, `boss`, `crush`, `team`).
- Translating from the English reference instead of the Korean: the English line is only there to confirm meaning.

## Few-Shot Reference Examples
1. `src`: "주지혁? 내 이름인데?" (Jihyuk to himself)
   - `vi`: "Joo Jihyuk? Tên tôi mà?"
2. `src`: "연우 언니 중국어 할 줄 알지?" (a younger woman to Yeonwoo, plain speech)
   - `vi`: "Chị Yeonwoo biết tiếng Trung mà, đúng không?"
3. `src`: "기억 났어, 왕소한" (Jihyuk to his first love, plain speech)
   - `vi`: "Nhớ ra rồi, Wang Sohan."
