# Style Guide: Nhật Bản hiện đại (`japanese-modern`)

## Setting
- Present-day Japan: school, office, apartment life, police, family. Covers romance, mystery and thriller FMV games.
- For a period piece (samurai, Edo) use a custom style file: the `cotrang` guide assumes a Chinese setting.

## Vietnamese Voice & Register
- Natural spoken Vietnamese, the way a well-subbed Japanese drama reads. Neither literary nor Gen-Z slang.
- Address forms follow the glossary `relationships` table first. When a pair is not listed, read the Japanese:
  - です・ます between near strangers or upward in rank → `tôi / anh`, `tôi / cô`, `em / anh`, `em / chị` by age.
  - Plain speech between friends of the same age → `tớ / cậu`; rougher men (`俺 / お前`) → `tôi / cậu`, or `tao / mày` only in a quarrel or between very close friends; between lovers → `anh / em`.
  - 敬語 to a customer or a superior → polite wording (`dạ`, `ạ`, `xin`), not archaic wording.
  - A lasting shift from です・ます to plain speech marks a change in the relationship: change the Vietnamese pair at that line. A single switched ending inside a scene is only tone.
- `あなた` said by a wife to her husband → `anh` / `mình`. Elsewhere it is a neutral "you": use the pair, never `bạn`.
- `彼` / `彼女` can mean `anh ấy` / `cô ấy` or `bạn trai` / `bạn gái`: decide from the scene.

## Names & Terms of Address
- Names in Hepburn romaji without macrons, family name first (`佐藤 結衣` → `Sato Yui`). Kanji names have several readings: take the reading from the game (voice, furigana, English version) and record it in the glossary. Never use a Hán-Việt reading.
- `-さん`, `-くん`, `-ちゃん`, `-様` → the name alone, or `anh / chị / cô / cậu / bé + name` when politeness matters. Never write `-san`, `-kun`, `-chan`, `-sama`.
- `先輩` → `anh` / `chị` (or `tiền bối` only if the glossary says so); `先生` → `thầy` / `cô` for a teacher, `bác sĩ` for a doctor, `luật sư` for a lawyer.
- `お兄ちゃん` / `お姉ちゃん` → `anh` / `chị`, only a sibling when the scene says so; `おじさん` / `おばさん` → `chú` / `bác` / `cô` by age.
- `部長`, `課長`, `社長` → `trưởng phòng`, `trưởng nhóm`, `giám đốc`, or the title set in the glossary.

## Reading Japanese Lines
- Subjects are dropped. Fix the actor before choosing a pronoun: `助けてくれた` = someone helped the speaker; `助けてあげた` = the speaker helped someone. Drop the subject in Vietnamese too when it still reads naturally.
- The predicate and the negation come at the end, so a sentence split over several cues must be read to its last cue first. Each cue still carries only its own part.
- `いい` / `結構です` / `大丈夫です` may accept or refuse: check the next line.
- Set phrases go by situation, not word by word: `お疲れ様` → `Vất vả rồi` / `Chào nhé`; `よろしくお願いします` → `Mong anh giúp đỡ` / `Nhờ cả vào anh`; `いただきます` → `Mời cả nhà` / `Ăn thôi`; `ただいま` / `おかえり` → `Em về rồi` / `Về rồi à`; `仕方ない` → `Đành chịu thôi`.
- Fillers and onomatopoeia (`えっと`, `あの`, `へえ`, `ドキドキ`) → Vietnamese equivalents (`Ờm`, `À này`, `Thế à`, `tim đập thình thịch`), not transliteration.
- Furigana in brackets after a word (`真実（しんじつ）`) is a reading aid: translate the word once.
- Keep each cue short enough to read in 1.5–3 s. Preserve inline tags and line breaks exactly.

## Forbidden
- `bạn` as a second-person pronoun.
- Kana or kanji left in the Vietnamese, and Japanese honorifics in romaji.
- Hán-Việt calques of Japanese kanji words (`大丈夫` is not `đại trượng phu`, `勉強` is not `miễn cưỡng`).
- Archaisms (`tại hạ`, `cô nương`, `ngươi`).

## English Voice & Register
- Natural contemporary spoken English with contractions. Drop honorifics the same way.

## Few-Shot Reference Examples
1. `src`: "佐藤さん、昨日は助けてくれてありがとうございました。" (a younger woman to a male colleague)
   - `en`: "Sato, thank you for helping me yesterday."
   - `vi`: "Anh Sato, hôm qua cảm ơn anh đã giúp em."
2. `src`: "俺がやったんじゃない。信じてくれよ。" (a man to a friend)
   - `en`: "I didn't do it. You've got to believe me."
   - `vi`: "Không phải tôi làm. Tin tôi đi mà."
3. `src`: "もういいよ、大丈夫だから。" (a woman to her boyfriend)
   - `en`: "It's okay now. I'm fine."
   - `vi`: "Thôi được rồi, em không sao đâu."
