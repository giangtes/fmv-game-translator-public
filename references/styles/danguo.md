# Style Guide: Dân Quốc Cận Đại / Gián Điệp / Phá Án (`danguo`)

## Setting
- China in the early Republican era (1919–1920s): Shanghai concessions, Guangzhou, Beijing under the Beiyang government.
- Underground revolutionaries, concession police (巡捕房), Beiyang intelligence bureaus, gangs, Japanese agents, Qing restorationists.
- Tone: tense spy-thriller and detective drama, grounded and adult. Neither wuxia-archaic nor modern-internet.

## Vietnamese Voice & Register
- Natural Vietnamese of the early 20th century, the way a period novel or a dubbed Republican-era film would read.
- Default pronouns: `tôi / anh / cô / ông / bà / cậu / em / chị`. Use `ngài` for high officials, `tiên sinh` for respected scholars or elders when the source uses 先生 as an honorific after a given name or alias.
- Formal and official speech: `trưởng quan`, `cục trưởng`, `thám trưởng`, `đốc biện`, `đại soái`.
- Gang speech: `đại đương gia`, `nhị đương gia`, `anh em`, `chị Minh`; hostile or contemptuous speech may use `mày / tao / hắn / ả / thằng`.
- Revolutionaries address each other as `đồng chí`.
- Qing loyalist speech keeps `cách cách`, `nô tài` where the source uses them.
- Chinese personal and place names: standard Hán-Việt readings. Japanese names: Hepburn romaji (Inoue Kazuo), not Hán-Việt.
- Keep each cue short enough for 1.5–3 s FMV reading. Drop subjects rather than guess a speaker's gender when the cue is ambiguous.
- Preserve inline tags such as `<b>...</b>` exactly.

## Forbidden
- Wuxia/palace archaisms: `tại hạ`, `bản tọa`, `bổn cô nương`, `sư huynh`, `sư muội`, `các hạ`, `ngươi` (except deliberately archaic Qing-loyalist speech).
- Modern slang and loanwords: `ok`, `okay`, `boss`, `sếp`, `flex`, `chill`, `cày`, `trà xanh`, `team`, `crush`.
- `bạn` as a second-person pronoun.

## Few-Shot Reference Examples
1. `src`: "宋先生"
   - `vi`: "Ông Tống."
2. `src`: "麻烦让一让"
   - `vi`: "Phiền nhường đường một chút."
3. `src`: "我们是来营救你的革命党同志"
   - `vi`: "Chúng tôi là đồng chí đảng Cách mạng, đến cứu anh."
4. `src`: "雷探长，巡捕房的人到了"
   - `vi`: "Thám trưởng Lôi, người của sở tuần bổ tới rồi."
5. `src`: "你就是胡杨"
   - `vi`: "Anh chính là Hồ Dương."
6. `src`: "您可是大清的格格出身"
   - `vi`: "Người vốn là cách cách của Đại Thanh cơ mà."
