# Việt hoá game Unity IL2CPP + YooAsset (mẫu: 隐藏真探)

Quy trình đã chạy trọn cho 隐藏真探 (appid 1647220). Các script `yincang_*` là bản cài đặt cho game này; game Unity/YooAsset khác dùng lại `yooasset_unpack.py`, `yooasset_repack.py`, `il2cpp_literals.py`, `dotnet_ldstr_patch.py` và chép-sửa các script `yincang_*`.

Mọi dữ liệu làm việc nằm trong `<thư mục game>/_yincang_i18n/` (không nằm trong repo). Bản gốc của mọi file bị sửa được sao lưu một lần vào `_yincang_i18n/backup_yoo/` (bundle, manifest, `.hash`) và `_yincang_i18n/backup_meta/` (`global-metadata.dat`).

| Việc | Script |
|---|---|
| Dịch phụ đề một chương (sổ tay → nháp → biên tập → sửa rò chữ Hán) | `scripts/story_translate.py --chapter 03 ...` |
| Áp dụng sửa của người soát (`{"vi": ...}` ghi thẳng, chỉ `note` thì gửi GLM) | `scripts/story_translate.py --chapter 03 --review notes_03.json ...` |
| Soát xưng hô theo nhãn người nói của bản dịch và bảng `relationships`: cặp chưa có trong bảng, câu dùng đại từ bảng không cho, nhãn viết sai tên; `--review-out` ra file cho `--review` | `scripts/speaker_check.py --final <out>/final --glossary examples/<game>_glossary.yaml` |
| Dịch bảng dữ liệu / chuỗi giao diện; sửa trực tiếp; dịch lại theo ghi chú | `scripts/csv_translate.py --table X [--fix fix.json] [--redo notes.json]` |
| Đề xuất bản biên tập cho mọi ô đã dịch, ra file riêng để duyệt rồi áp bằng `--fix` | `scripts/csv_translate.py --table X --polish proposals.json` |
| Xem / ghi câu phụ đề đã duyệt (kiểm câu gốc khi vá) | `scripts/yincang_subtitle_wording.py --show VIDEO:A-B` / `--set VIDEO:CUE=TEXT` |
| Soát xưng hô lệch nhau giữa các câu gần nhau (chạy trong bước vá, chặn khi còn cờ chưa duyệt) | `scripts/vi_address_lint.py <srt-dir> --accept examples/yincangzhentan_address_lint_ok.json`; `--benchmark <raw-srt> --wording <wording.json>` chấm độ bắt lỗi trên game đã duyệt |
| Tìm nhãn giao diện mà bản dịch tràn khung → bật Best Fit (tự chạy trong lệnh vá) | `scripts/yincang_ui_fit.py --work-dir <_yincang_i18n>` |
| Liệt kê chuỗi chữ Hán trong assembly .NET (tpgame.dll của HybridCLR) | `scripts/dotnet_ldstr_patch.py list tpgame.dll sites.json` |
| Dựng tpgame.dll đã dịch (tự chạy trong lệnh vá) | `scripts/yincang_dll_patch.py --work-dir <_yincang_i18n> --out <file>` |
| Đếm chữ Hán còn sót (exit 1 nếu còn) | `scripts/yincang_audit.py --work-dir <_yincang_i18n>` |
| Vá toàn bộ vào game (phụ đề, bảng, chữ prefab, font, chuỗi code) | `scripts/yincang_patch_all.sh` |
| Gỡ bản Việt hoá (khôi phục file gốc) | `scripts/yincang_unpatch.sh` |
| Đóng gói bản vá hiện tại thành zip cài cho máy khác cùng bản game | `scripts/yincang_portable.sh` |

Font thiếu dấu tiếng Việt được thay dữ liệu bằng font cùng kiểu có sẵn trong game theo `examples/yincangzhentan_fonts.json` (font Latin như Urbanist chỉ hiện chữ tiếng Anh và số nên giữ nguyên). Nhãn nào bản dịch dài hơn khung thì được bật Best Fit (co chữ tới tối thiểu 50%, không bao giờ lớn hơn cỡ gốc). Chuỗi do code hiển thị được sửa trong bảng string literal của `global-metadata.dat` (`scripts/il2cpp_literals.py`). Phần lớn code giao diện nằm trong assembly HybridCLR `tpgame.dll` (bundle `assets_aot_hotupdatedlls_tpgame_dll.bundle`): chỉ những vị trí `ldstr` hiển thị chữ mới được đổi (`examples/yincangzhentan_dll_plan.json`); vị trí dùng chuỗi để so sánh/tra cứu giữ tiếng Trung. Số chương/tiết hiện bằng chữ số ("Chương 1 · Tiết 2"). Ô chữ cần cách dịch hoặc cỡ chữ/khung riêng theo vị trí trong bố cục (tiêu đề cột kho tư liệu, nút menu chính, câu hỏi và lựa chọn ở màn suy luận) nằm trong `examples/yincangzhentan_ui_overrides.json`; ô đã dịch bị tắt hiệu ứng giãn chữ.

Gợi ý của các minigame (kho `MiniGameHintDatabase`, bundle `assets_tpgame__resources_minigamehints.bundle`) được trích ra `ui_src/HintStrings.csv` bằng `scripts/yincang_hints.py extract`, dịch bằng `csv_translate.py --table HintStrings` và vá cùng các bundle khác. Các màn đố chữ Hán (câu đố trên báo, cáo thị vị thuốc, ghép câu thơ) giải bằng cách chọn chữ Hán, nên lời đố và gợi ý của chúng dùng câu chữ đã duyệt trong `examples/yincangzhentan_wording.json`: giữ chữ Hán, kèm âm Hán Việt. Phụ đề cần câu chữ duyệt riêng (bài thơ trên giấy gói trà giữ chữ Hán cho màn ghép chữ ngay sau đó; thơ la bàn dùng một cách dịch thống nhất) nằm trong `examples/yincangzhentan_subtitle_wording.json` và được áp khi vá, có kiểm tra câu gốc.

Cả hai script vá/gỡ từ chối chạy khi `Yinmi.exe` đang mở. Mỗi lần vá luôn dựng lại từ bản gốc và gồm toàn bộ những gì đã dịch, nên chạy lại bao nhiêu lần cũng được.

**Sau khi Steam cập nhật game:** bản cập nhật chỉ thay những bundle nó đổi (và đổi manifest), nên game mất Việt hoá; bundle không đổi vẫn là bản đã vá nằm lại trong game, không còn là bản gốc.
1. Đổi tên `_yincang_i18n/backup_yoo` (giữ để đối chiếu) và tạo `backup_yoo` mới: bundle nào manifest mới vẫn trỏ cùng file thì chép từ bản sao lưu cũ; bundle bị cập nhật thì chép bản mới từ game (kiểm CRC/size theo manifest mới); thêm `DefaultPackage_<version>.bytes/.hash` và `BuiltinCatalog.*` mới. `backup_meta` vẫn dùng được nếu bản cập nhật không ghi `global-metadata.dat` (ngày sửa file vẫn là ngày vá).
2. Trích lại từ bản gốc, không từ thư mục game: tạo một thư mục tên `DefaultPackage` chứa liên kết tới file game, đè bằng liên kết tới `backup_yoo/*`, thêm `DefaultPackage.version`; chạy `yooasset_unpack.py` và `yincang_scan_ui.py` với `--package-dir` trỏ vào đó. So `extracted_csv`/`extracted_srt` với bản cũ để biết phần đổi.
3. Cache bản dịch CSV khoá theo dòng, nên bảng nào đổi thì chạy `csv_translate.py --table <T> --remap-from <csv cũ>`: ô có cùng nguyên văn giữ bản dịch, ô sửa hoặc dòng chèn thêm được dịch lại. Chạy `scripts/yincang_audit.py`; phụ đề đổi thì dịch bằng `story_translate.py`.
4. Chạy `scripts/yincang_patch_all.sh`. Nếu `il2cpp_literals.py` báo không tìm thấy chuỗi, code game đã đổi — cập nhật `ui_src/CodeStrings.csv`. Nếu `yincang_dll_patch.py` cảnh báo "planned uses no longer found", code tpgame.dll đã đổi: chạy lại `dotnet_ldstr_patch.py list`, soát và cập nhật `examples/yincangzhentan_dll_plan.json` (thêm chuỗi mới vào `ui_src/DllStrings.csv` rồi dịch bằng `csv_translate.py --table DllStrings`). Nếu báo override "expects … found …", prefab đã đổi: cập nhật `examples/yincangzhentan_ui_overrides.json`. Nếu kho gợi ý minigame đổi, chạy lại `yincang_hints.py extract` rồi `csv_translate.py --table HintStrings --remap-from <HintStrings.csv cũ>`; nếu `yincang_subtitle_wording.py` báo "expects …", câu thoại gốc đã đổi: cập nhật `examples/yincangzhentan_subtitle_wording.json`.

---

## Cài sang máy khác (laptop)

Máy khác không cần repo hay WSL. Sau mỗi lần vá trên máy chính:

1. `scripts/yincang_portable.sh` dựng `_yincang_i18n/laptop_patch/YinmiVietHoa-<phiên bản dữ liệu>.zip` (chỉ dựng khi game đang mang đúng bản vá đã dựng).
2. Đưa zip lên GitHub Release của một repo **private** (zip chứa dữ liệu game, không đăng công khai, không vào git):
   `gh release create viethoa-<phiên bản dữ liệu> <zip> -R <repo-private-của-bạn> --title ... --notes ...` (bản vá mới cùng phiên bản game: `gh release upload <tag> <zip> --clobber`).
3. Trên máy kia (Windows, `gh` đã đăng nhập tài khoản có quyền đọc repo), trong PowerShell:
   ```powershell
   gh release download viethoa-<phiên bản dữ liệu> -R <repo-private-của-bạn> -p "*.zip" -D $env:TEMP\viethoa --clobber
   Expand-Archive $env:TEMP\viethoa\YinmiVietHoa-*.zip $env:TEMP\viethoa -Force
   powershell -ExecutionPolicy Bypass -File $env:TEMP\viethoa\YinmiVietHoa\viethoa.ps1   # thêm -Action uninstall để gỡ
   ```
   Script tự tìm game qua thư viện Steam, từ chối khi game đang mở hoặc phiên bản dữ liệu khác `package.json`, sao lưu bản gốc vào `<game>\_viethoa_backup` rồi kiểm tra từng file đã chép. Tắt game trước khi chạy; sau đó mở game xem màn hình chính tiếng Việt.

## Bài học (từ các vòng soát và vá)

**Vá**
- Chỉ vá khi game đã tắt (`tasklist.exe /FI "IMAGENAME eq Yinmi.exe" < /dev/null`); mọi exe Windows gọi từ WSL đều nhận `< /dev/null`, nếu không lệnh treo chờ stdin.
- Thử trước bằng `DRY_RUN=1 scripts/yincang_patch_all.sh`: dựng và kiểm mọi thứ trong `_yincang_i18n/patched`, không đụng game. Lỗi "expects … found …" nghĩa là dữ liệu gốc đã đổi, sửa file wording/override chứ đừng nới kiểm tra.
- Sau khi vá: so `patched/*.bundle` với bản trong game (phải trùng byte), chạy game 60 giây, tìm `Exception` và `PresentMainAfterIntro` trong `%USERPROFILE%/AppData/LocalLow/BigFish/Yinmi/Player.log`.

**Nhãn người nói (dịch phụ đề)**
- `story_translate.py` bắt mô hình ghi người nói và người nghe cho từng câu (`speaker`, `to` trong `final/*.json`). Lỗi xưng hô đến từ hai chỗ: cặp đó không có dòng nào trong `relationships` nên mô hình đoán (game này: Tào → Cố được gán đúng nhưng vẫn ra "cô"), hoặc nhãn gán nhầm người (câu của Tào gán cho Inoue, "Tống → Tống" cho độc thoại là đúng).
- Sau khi dịch nháp chương đầu, chạy `speaker_check.py`: điền dòng `relationships` cho các cặp nhiều câu nhất trong mục "missing pair" trước khi dịch tiếp, rồi `--review-out notes.json` và `story_translate.py --review notes.json` để dịch lại các câu bị cờ.
- Trên game này (bản dịch thô, bảng quan hệ hiện tại): cờ trúng 9/16 câu xưng hô người soát đã sửa; bản đã duyệt còn 30 cờ, phần lớn là nhãn sai chứ không phải câu sai. Bảng còn 392 cặp chưa có dòng, lớn nhất là Tống ↔ Cố (~980 câu). Dòng có nhiều giai đoạn (tôi/cô rồi anh/em) được gộp thành một tập, nên đổi giai đoạn sai thì không bắt được.

**Câu chữ đã duyệt**
- Sửa một câu phụ đề: `scripts/yincang_subtitle_wording.py --show VIDEO:A-B` để xem nguồn và bản hiện tại, `--set VIDEO:CUE=TEXT` để ghi; script tự lấy câu gốc và giữ định dạng file nên diff chỉ có phần sửa.
- Khi bước vá dừng vì `vi_address_lint.py` báo cờ: xem hai câu bằng `--show`; nếu sai người nói thì sửa bằng `--set`, nếu là hai người khác nhau (cảnh ba người, chuyển cảnh) thì thêm khoá `VIDEO:A-B` vào `examples/yincangzhentan_address_lint_ok.json`. Luật chỉ bắt cặp họ hàng (chú/cháu) đứng cạnh "cô"; đổi vai trong cùng cặp anh/em thì không bắt được. Trên game này luật bắt 8/13 lỗi xưng hô đã biết của bản dịch thô với 13 cờ cần soát.
- Video là HLS mã hoá AES, không trích được khung hình: người nói phải suy ra từ mạch truyện. Khi không chắc, chọn cách xưng hô đúng cho mọi khả năng (vd "ông ấy" thay "thầy") và báo người dùng.
- Soát xưng hô theo cặp nhân vật qua toàn bộ cảnh có mặt họ (grep tên trong bản dịch), không chỉ câu được báo: quan hệ đổi theo mạch (tôi/cô → anh/em khi cưới; "thầy" chỉ dành cho học trò của Tào). Ghi ma trận xưng hô vào glossary.
- Lựa chọn (`ChooseText`) rẽ nhánh nên dịch phải khớp hệ quả: đọc `StoryLine.csv` (cột `LoadMov`, `Choose_ID`, `TempEvent`) để biết mỗi đáp án dẫn tới đâu.

**Giao diện**
- Chữ bị cụt dù đã bật Best Fit: khung cha có `Mask`/`RectMask2D` (thường có chiều rộng chạy animation). Dùng override `set` để thu `m_SizeDelta` của ô chữ (path kết thúc bằng ` (rect)`) và bật Best Fit; repack báo lỗi nếu giá trị thiết kế không khớp.
- Chữ vẽ sẵn trong sprite (vd 通关达成) không dịch được bằng chuỗi.

**Hỏi đáp cốt truyện**
- Trả lời từ dữ liệu, không từ trí nhớ: `GameClearEndingInfo.csv` (mô tả mọi kết thúc), `AchievementInfo.csv`, `StoryLine.csv` (đường rẽ). Biến tạm (`TempValueInfo.csv`, vd `李明月存活`) chỉ là trạng thái tại điểm kiểm tra, không phải kết cục cuối — đọc phụ đề của chính cảnh kết. Cảnh báo spoiler trước khi kể.
