# FMV Game Translator (`fmv-game-translator` v3.5.0)

Bộ công cụ dịch **phụ đề game FMV, game cốt truyện và tiểu thuyết** sang tiếng Việt bằng LLM, giữ nhất quán tên riêng và xưng hô.

| Bạn muốn dịch | Định dạng | Nguồn | Công cụ |
|---|---|---|---|
| Phụ đề game | `.srt`, `.vtt`, `.ass`/`.ssa` | Trung, Nhật, Anh | [`translate_fmv_srt.py`](#hướng-dẫn-chạy-nhanh-phụ-đề) |
| Tiểu thuyết, web novel | `.txt`, `.epub`, thư mục chương | Trung, Nhật, Hàn, Anh | [`novel_translate.py`](#dịch-tiểu-thuyết) |
| Game Unity (YooAsset) | bundle, bảng CSV, giao diện, chuỗi code | Trung | [Playbook Unity](references/unity-yooasset-localization.md) |
| Game lưu chữ trong SQLite | `.db` | Hàn, Trung, Anh | [Playbook SQLite](references/sqlite-mdb-localization.md) |

Phụ đề có thể xuất chỉ tiếng Việt (`vi-only`) hoặc song ngữ Anh–Việt (`bilingual`).

## Bắt đầu

```bash
git clone https://github.com/giangtes/fmv-game-translator-public.git
cd fmv-game-translator-public
```

Cần:
- Python 3.9 trở lên trên Linux, macOS hoặc WSL. Dịch phụ đề và tiểu thuyết chỉ dùng thư viện chuẩn; vá game Unity cần thêm `pip install UnityPy pillow pefile dnfile`, còn `speaker_check.py` cần `pyyaml`.
- CLI `omp` đã cấu hình model, mặc định `ollama-cloud/deepseek-v4.1-flash:1017`, đổi bằng `--model`. `novel_translate.py` và `story_translate.py` cũng nhận `--model claude-…` qua Claude CLI.

Agent dùng repo như một skill qua [SKILL.md](SKILL.md).

## Xem thử bản dịch

| Game | Câu gốc | Bản Việt |
|---|---|---|
| 隐藏真探 | 你有事情瞒着我 | Cháu có chuyện giấu chú. |
| 隐藏真探 | 你背后到底是什么人 | Kẻ đứng sau ông rốt cuộc là ai? |
| 隐藏真探 (câu đố) | 甘字断横梁，多载鬓已斑。 | Chữ 甘 (cam) gãy mất một xà ngang; bao năm tháng trôi qua, tóc mai đã điểm sương. |
| Hoa Mãn Lâu | Bullying Frost (tên bị dịch máy hỏng) | Liễu Khi Sương |

Cùng một chữ 你, bản Việt chọn "cháu" hay "ông" tuỳ người nói. Đây là bản cuối, máy dịch rồi người soát. [Xem thêm ví dụ từ 4 game](docs/showcase.md).

## Đã dùng cho

- **Hoa Mãn Lâu (花满楼)**: 610 file, 16.121 dòng thoại, cổ trang, nguồn tiếng Anh dịch máy, kèm mod BepInEx sửa font.
- **Rebooted Fate (逆袭重启)**: 349 file, 5.531 dòng thoại, hiện đại, nguồn tiếng Trung.
- **隐藏真探**: game Unity thời Dân Quốc, vá cả phụ đề, giao diện, font và chuỗi trong code.
- **The Serena Villa Files**: phim tình cảm Hàn Quốc, chữ nằm trong SQLite.

Dịch tiếng Nhật và tiểu thuyết là phần mới, đến nay chỉ thử trên mẫu ngắn. Hãy dịch thử vài cảnh hoặc vài chương trước khi chạy hết.

---

## Cấu trúc dự án

```text
fmv-game-translator-public/
├── scripts/
│   ├── translate_fmv_srt.py      # Engine dịch chính (chunking, sliding window, Trie dict, pre-normalize, Scene Card)
│   ├── extract_candidates.py     # Pass 1: quét toàn bộ phụ đề trích tên riêng/xưng hô + gợi ý Hán-Việt
│   ├── fetch_dicts.py            # Tải từ điển mã nguồn mở (hanviet.csv, idiom.csv) về ~/.cache/
│   ├── qa_check_srt.py           # Pass 3: kiểm tra placeholder, tag, CJK sót, từ hiện đại lọt cổ trang, CPS/CPL
│   ├── story_translate.py, csv_translate.py   # Dịch theo chương / theo bảng CSV (game Unity)
│   ├── novel_translate.py        # Dịch tiểu thuyết .txt/.epub theo chương, có trí nhớ cốt truyện
│   ├── yooasset_*.py, il2cpp_literals.py, dotnet_ldstr_patch.py  # Trích/vá bundle YooAsset, metadata IL2CPP, assembly .NET
│   ├── yincang_*.py, yincang_*.sh             # Bản cài đặt cho 隐藏真探 (vá, gỡ, soát, câu chữ đã duyệt)
│   ├── serena_*.py               # Trích/vá database SQLite của The Serena Villa Files
│   ├── vi_address_lint.py, speaker_check.py, review_pack.py  # Soát xưng hô, đóng gói cho người soát
│   └── tests/
├── references/
│   ├── glossary-template.yaml    # Mẫu glossary nhân vật, giới tính, ma trận xưng hô, pre_replace
│   ├── unity-yooasset-localization.md  # Playbook việt hoá game Unity IL2CPP + YooAsset và bài học
│   ├── sqlite-mdb-localization.md  # Playbook game giữ chữ trong database SQLite (The Serena Villa Files)
│   ├── styles/                   # Style guides: cotrang, danguo, modern, xianxia, western, korean-modern, japanese-modern, novel
│   └── dicts/                    # Từ điển TSV tích hợp sẵn (ZH, JA và EN dịch máy sang VI, theo thể loại)
├── unity_mod/
│   └── HuamanlouFix/             # Mẫu plugin BepInEx 5 (C#) sửa font UGUI/AVProVideo & thay thế chuỗi UI
├── examples/
│   ├── huamanlou_glossary.yaml   # Glossary thực chiến cho Hoa Mãn Lâu (cổ trang, nguồn EN MT + pre_replace)
│   ├── rebooted_fate_glossary.yaml # Glossary thực chiến cho Rebooted Fate (hiện đại, nguồn ZH gốc)
│   └── yincangzhentan_*          # Glossary, font, kế hoạch dll, override giao diện, câu chữ đã duyệt của 隐藏真探
├── SKILL.md
├── pyproject.toml
└── README.md
```

---

## Tính năng chính (phụ đề)

1. **Đa định dạng, không làm hỏng timing/tag**: Hỗ trợ `.srt` (giữ nguyên `<b>...</b>` và CRLF `\r\n`), `.vtt` (giữ `WEBVTT`, `NOTE`, cue settings), `.ass`/`.ssa` (giữ nguyên header, style và tag đầu dòng `{\an8}`).
2. **Đa thể loại & Từ điển động theo từng chunk (Prefix-Trie)**: Tự động nạp bộ từ điển đúng theo cặp `(style, source_lang)` (`cotrang`, `modern`, `xianxia`, `western`, `japanese-modern`), hỗ trợ thêm từ điển ngoài (`idiom.csv` 30.885 thành ngữ, `VietPhrase.txt` UTF-16, `.tsv` riêng).
3. **Chuẩn hóa cứng trước khi gọi LLM (`pre_replace` / `mt_bugs`) — mặc định BẬT**:
   - Đọc mục `pre_replace:` và `characters[].mt_bugs:` trong `glossary.yaml`.
   - Thay thế chính xác (có kiểm tra biên từ cho ASCII, ưu tiên cụm dài trước) các lỗi dịch máy của bản gốc tiếng Anh (ví dụ `Bullying Frost` → `Liu Qishuang`) **trước khi gửi vào LLM**, giúp triệt tiêu hoàn toàn lỗi dịch nửa vời như `"Bắt nạt Khi Sương"`.
   - Có thể tắt bằng `--no-pre-normalize`.
4. **Pass 1.5 Scene Card (`--scene-card`) — tùy chọn nâng cao ngữ cảnh**:
   - Với các cảnh dài (`>= --scene-card-min-cues`, mặc định `15` câu), chạy trước 1 lần phân tích toàn bộ file cảnh để tạo **Scene Card** (bối cảnh, nhân vật & giới tính xuất hiện trong cảnh, lượt thoại/xưng hô, cảm xúc) và lưu cache tại `cache/<tên_file>.scene_card.txt`.
   - Tiêm Scene Card vào mọi chunk của cảnh đó, giảm mạnh lỗi nhầm vai vế/giới tính trên các file `.srt` không ghi tên người nói.
5. **An toàn & phục hồi thông minh**:
   - Xếp hàng song song theo từng chương (`ch_01`, `grp_ch_01`, ...) để giữ mạch `sliding window` liền nhau.
   - Checkpoint JSON atomic theo từng file — chạy lại tự bỏ qua file đã xong.
   - Kiểm tra bảo toàn placeholder (`{0}`, `{name}`, `%s`, `{{var}}`) & inline tag (`<i>`, `<color=...>`), tự retry kèm gợi ý lỗi và chia đôi chunk (`bisect`) nếu một đoạn lỗi.

---

## Hướng dẫn chạy nhanh: phụ đề

### Bước 0: Tải từ điển Hán-Việt & Thành ngữ (chỉ làm 1 lần)
```bash
python3 scripts/fetch_dicts.py --set core
```

### Bước 1: Quét phụ đề gốc để lập `glossary.yaml`
```bash
python3 scripts/extract_candidates.py \
  --input-dir /path/to/game/Subtitles/Zh \
  --hanviet ~/.cache/fmv-game-translator/dicts/hanviet.csv \
  --out-json candidates.json
```
Sau đó copy `references/glossary-template.yaml` (hoặc xem `examples/`) để điền tên nhân vật, giới tính, ma trận xưng hô và `pre_replace` (nếu dịch từ tiếng Anh dịch máy).

### Bước 2: Chạy dịch hàng loạt

**Trường hợp A — Game có phụ đề tiếng Trung gốc (`zh`, khuyến nghị mạnh nhất):**
```bash
python3 scripts/translate_fmv_srt.py \
  --input-dir /path/to/Subtitles/Zh \
  --out-vi ./out_vi \
  --cache-dir ./cache \
  --glossary ./glossary.yaml \
  --mode vi-only \
  --style modern \
  --source-lang zh \
  --dict ~/.cache/fmv-game-translator/dicts/idiom.csv \
  --workers 8
```

**Trường hợp B — Game chỉ có phụ đề tiếng Anh dịch máy (`en`, bật `--scene-card` để tăng độ bám bối cảnh):**
```bash
python3 scripts/translate_fmv_srt.py \
  --input-dir /path/to/Str/en \
  --out-vi ./out_vi \
  --cache-dir ./cache \
  --glossary ./examples/huamanlou_glossary.yaml \
  --mode vi-only \
  --style cotrang \
  --source-lang en \
  --scene-card \
  --workers 8
```

**Trường hợp C — Game tiếng Nhật (`ja`):**
```bash
python3 scripts/translate_fmv_srt.py \
  --input-dir /path/to/Subtitles/Ja \
  --out-vi ./out_vi \
  --cache-dir ./cache \
  --glossary ./glossary.yaml \
  --mode vi-only \
  --style japanese-modern \
  --source-lang ja \
  --scene-card \
  --workers 8
```
File Shift_JIS được đọc trực tiếp. Tên người Nhật dùng romaji (`佐藤` → `Sato`), nên hãy ghi cách đọc đúng vào `glossary.yaml`. Câu còn sót kana được dịch lại; câu nào vẫn sót thì `qa_check_srt.py` liệt kê. Game Unity theo cốt truyện dùng `story_translate.py --source-lang ja --style references/styles/japanese-modern.md`; riêng `csv_translate.py` (bảng giao diện) vẫn chỉ nhận tiếng Trung.

### Bước 3: Chạy QA tự động
```bash
python3 scripts/qa_check_srt.py \
  --backup-dir /path/to/Subtitles/Zh \
  --out-vi ./out_vi \
  --mode vi-only \
  --style modern \
  --max-cps 28
```

---

## Giải quyết bài toán "Mù bối cảnh" trên game FMV (Lộ trình nâng cao)

Các file `.srt` của game FMV thường **không có nhãn người nói** (`Speaker:`). Khi game lại mã hóa file tiếng Trung gốc và chỉ để mở bản tiếng Anh dịch máy kém (như *Hoa Mãn Lâu*), mọi công cụ chỉ đọc text sẽ gặp trần giới hạn tự nhiên với đại từ `I / you / he / she`.

Ba tầng giải pháp theo thứ tự từ nhanh đến triệt để nhất:
1. **Tầng 1 (Đã tích hợp — miễn phí):** `pre_replace` / `mt_bugs` chuẩn hóa cứng tên riêng & cụm dịch máy sai trước khi vào LLM.
2. **Tầng 2 (Đã tích hợp — thêm ~1 request/file):** `--scene-card` đọc toàn cảnh trước khi dịch từng chunk 25 câu để chốt dàn nhân vật & quan hệ xưng hô trong cảnh.
3. **Tầng 3 (Đích đến tối ưu cho game FMV — Multimodal Audio/Video ASR + Speaker Diarization):**
   - Đọc trực tiếp track âm thanh từ video `.mp4` phát công khai trong game (`StreamingAssets/Video/`), không hề đụng vào file `.srt` mã hóa.
   - Dùng **Whisper / WhisperX + pyannote** (hoặc **Gemini Multimodal**) để: (a) tách lời thoại tiếng Trung chuẩn từ diễn viên lồng tiếng, và (b) gán nhãn giọng nói `[NAM]` / `[NỮ]` / `[Speaker_A]` cho từng mốc timestamp khớp với `.srt`.
   - Khi mỗi câu thoại đã có nhãn người nói + lời Trung gốc, tỷ lệ sai xưng hô (`nàng/ta`, `huynh/muội`) sẽ giảm về gần như 0%.

---

## Dịch tiểu thuyết

Nhận `.txt`, `.epub` hoặc thư mục mỗi chương một file `.txt`/`.md`; nguồn Trung, Nhật, Hàn, Anh. Kết quả ra cùng định dạng.

```bash
# 1. Đọc 10 chương đầu, lập bảng tên nháp
python3 scripts/novel_translate.py prepare --input book.epub --work work/

# 2. Soát work/glossary_draft.yaml (tên, giới tính, xưng hô, đại từ lời kể), lưu thành work/glossary.yaml, rồi dịch
python3 scripts/novel_translate.py translate --input book.epub --work work/ \
  --glossary work/glossary.yaml --style xianxia --polish --out book.vi.epub
```

Dừng giữa chừng thì chạy lại đúng lệnh cũ để tiếp tục. Nên dịch thử `--chapters 1-3`, đọc rồi mới chạy cả truyện. `--redo 12` dịch lại một chương; `work/qa.md` liệt kê chỗ cần xem và tên máy tự đặt.

| | Phụ đề FMV | Tiểu thuyết |
|---|---|---|
| Đơn vị | câu thoại có mốc giờ | đoạn văn, gồm lời kể và lời thoại |
| Độ dài câu | rút gọn để kịp đọc | dịch đủ, đoạn ngắn bất thường bị dịch lại |
| Trí nhớ | vài câu trước, thẻ cảnh | tóm tắt các chương trước, tên và xưng hô đã dùng |
| Thứ tự | nhiều chương song song | lần lượt từng chương, vì chương sau cần trí nhớ của chương trước |
| Định dạng | giữ mốc giờ, thẻ | giữ nguyên trang EPUB, ảnh, mục lục |

Giới hạn: không đọc PDF và EPUB có DRM; tên sách trong EPUB giữ nguyên bản gốc; mục lục chỉ đổi khi nhãn trùng với tiêu đề trong bài.

Ý tưởng tham khảo (không dùng mã của họ): [DelTA](https://github.com/YutongWang1216/DocMTAgent) (bộ nhớ nhiều tầng), [Tolmach](https://github.com/KazKozDev/book-translator) (bảng tên duyệt trước, sửa nhỏ có kiểm tra), [cipher](https://github.com/Siddhj2206/cipher) (rút tên sau mỗi chương, theo dõi trạng thái), [bilingual_book_maker](https://github.com/yihong0618/bilingual_book_maker) (tóm tắt chuyển giao), [epub-translator](https://github.com/oomol-lab/epub-translator) (giữ cấu trúc EPUB).

---

## Việt hoá game Unity IL2CPP + YooAsset (隐藏真探)

Quy trình vá trực tiếp bundle, bảng dữ liệu, font, chuỗi trong code (không mod runtime), cách cập nhật sau khi game đổi phiên bản và các bài học soát dịch nằm trong [references/unity-yooasset-localization.md](references/unity-yooasset-localization.md).

## Việt hoá game giữ chữ trong database SQLite (The Serena Villa Files)

Cách dò kho chữ, chọn ô ngôn ngữ, dịch, vá và dữ liệu lối chơi nằm trong [references/sqlite-mdb-localization.md](references/sqlite-mdb-localization.md).

---

## Chạy bộ Unit Test

```bash
python3 -m unittest discover -s scripts/tests -v
```

Test không gọi model và không cần mạng.

---

## Giấy phép

Mã nguồn theo [giấy phép MIT](LICENSE). Tên game và các chuỗi trích từ game trong `examples/` thuộc về nhà phát hành tương ứng. Repo không chứa dữ liệu game; hãy dùng với bản game hoặc sách mà bạn có quyền sử dụng.
