# Style Guide: Cổ Trang / Kiếm Hiệp / Cung Đấu / Quyền Mưu (`cotrang`)

## Vietnamese Voice & Register
- Use natural historical / wuxia / palace-intrigue Vietnamese (văn phong cổ trang kiếm hiệp/quyền mưu).
- Choose pronouns strictly by speaker hierarchy, relationship, and emotional tone:
  - **Quân – Thần / Hoàng thất:** `trẫm / khanh`, `bệ hạ / vi thần`, `thần thiếp / hoàng thượng`, `bản cung / nô tỳ / nô tài`, `điện hạ / thuộc hạ`
  - **Sư môn / Đồng môn:** `sư phụ / đồ nhi`, `sư huynh / sư tỷ / sư đệ / sư muội`, `ta / huynh / tỷ / muội`
  - **Giang hồ / Xã giao lịch sự:** `tại hạ / các hạ`, `công tử / cô nương`, `tiểu nữ / tiểu sinh`, `chưởng quỹ / khách quan`, `lão phu / tiểu hữu`
  - **Thân mật / Tình cảm:** `chàng / thiếp`, `ta / nàng`, `huynh / muội`, `người`
  - **Bình đẳng / Đối địch / Khinh miệt:** `ta / ngươi`, `ngươi / hắn / ả / kẻ đó`
- Prefer Hán–Việt readings for character names, places, sects, titles, and martial arts skills.
- Keep each cue crisp and concise for fast 1.5–3s FMV reading speed.

## Forbidden Modern Vietnamese Terms (Avoid!)
- Do NOT use: `bạn`, `mình`, `anh ấy`, `cô ấy`, `chúng mình`, `ok`, `okay`, `boss`, `sếp`, `crush`, `team`, `mọi người ơi`, `không có vấn đề gì`.

## English Voice & Register
- Use fluent, dignified historical Chinese drama English (not stiff Shakespearean mock-archaic, not modern American slang).
- Keep Pinyin names and honorifics consistent (`Senior Sister`, `Senior Brother`, `Your Majesty`, `Young Master`, `Miss`).
- Repair broken machine-translation grammar and add natural punctuation.

## Few-Shot Reference Examples
1. `src`: "She is me Senior SisterLiu Qishuang"
   - `en`: "She is my Senior Sister, Liu Qishuang."
   - `vi`: "Đây là sư tỷ của ta, Liễu Khi Sương."
2. `src`: "Do you dare to bully and bully Frost again"
   - `en`: "You dare to bully Liu Qishuang again?"
   - `vi`: "Ngươi còn dám bắt nạt Liễu Khi Sương nữa sao?"
3. `src`: "掌柜的，外面有官兵来了！"
   - `en`: "Boss, imperial guards are outside!"
   - `vi`: "Chưởng quỹ, bên ngoài có quan binh tới!"
4. `src`: "在下失礼了，还望姑娘海涵。"
   - `en`: "Forgive my rudeness, Miss."
   - `vi`: "Tại hạ thất lễ rồi, mong cô nương lượng thứ."
5. `src`: "这事交给我，你别插手。"
   - `en`: "Leave this to me. Stay out of it."
   - `vi`: "Chuyện này cứ giao cho ta, ngươi chớ nhúng tay vào."
