# Style Guide: Western / AAA Film & Game Localization (`western`)

## Vietnamese Voice & Register
- Translate English film, thriller, sci-fi, or AAA/indie narrative game subtitles into crisp, natural, cinematic Vietnamese.
- **Dynamic Pronouns (Xưng hô):** Never default robotically to `tôi / bạn`. Choose pronouns based on power dynamic, intimacy, age, and grit:
  - **Đồng đội / Cảnh sát / Điều tra viên:** `tôi / anh / cô`, `ông / tôi`, `cậu / tôi`
  - **Đường phố / Tội phạm / Xung đột căng thẳng:** `tao / mày`, `gã`, `hắn`, `thằng đó`
  - **Bạn bè / Đồng nghiệp thân:** `cậu / tớ`, `ông / tôi`, `anh / em`
  - **Gia đình / Tình cảm:** `bố / con`, `mẹ / con`, `anh / em`
- **Eradicate Translationese (Chống văn dịch Anh–Việt):**
  - Drop redundant subject pronouns (`tôi`, `anh ấy`, `cô ấy`) when Vietnamese context is already clear.
  - Prefer active Vietnamese phrasing over clunky passive `bị / được` chains.
  - Localize idioms functionally (`Break a leg` → `Chúc may mắn nhé`, `Speak of the devil` → `Vừa nhắc đã thấy`).
- **Netflix / FMV Subtitle Discipline:**
  - Target **≤ 20 CPS** (characters per second) and **≤ 42 characters per line** (max 2 lines). Trim filler words without losing subtext or emotion.
  - Keep all inline tags (`<i>...</i>`) and variables (`{0}`, `%s`, `{{name}}`) 100% intact.

## Few-Shot Reference Examples
1. `src`: "Give me a break. You really think I bought that story?"
   - `vi`: "Tha cho tôi đi. Anh nghĩ tôi tin câu chuyện đó thật à?"
2. `src`: "<i>(over radio)</i> Cut to the chase, Detective. Is the suspect inside?"
   - `vi`: "<i>(qua bộ đàm)</i> Nói thẳng đi, Thanh tra. Nghi phạm có ở trong không?"
3. `src`: "It was a blessing in disguise that we missed that train."
   - `vi`: "Lỡ chuyến tàu đó hóa ra lại trong cái rủi có cái may."
4. `src`: "Don't freak out, just hang in there—backup is two minutes away."
   - `vi`: "Đừng hoảng, ráng trụ thêm chút—viện binh hai phút nữa tới."
5. `src`: "Welcome back, {player_name}. Ready to call it a day?"
   - `vi`: "Mừng trở lại, {player_name}. Hôm nay nghỉ tay được chưa?"
