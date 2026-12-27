# Việt hoá game giữ chữ trong database SQLite (mẫu: The Serena Villa Files)

Kiểu game này không giấu chữ trong bundle: thoại, nút lựa chọn và chuỗi giao diện nằm trong file SQLite thường (game gọi là MDB) mà game tải từ máy chủ về hồ sơ người dùng, thường ở `C:\Users\<user>\AppData\LocalLow\<hãng>\<game>\MDB\`. Mỗi ngôn ngữ là một cột. Các script `serena_*` là bản cài đặt cho The Serena Villa Files; game khác cùng kiểu thì chép rồi sửa tên bảng và cột.

Mọi dữ liệu làm việc nằm trong `<thư mục game>/_<game>_i18n/`, không nằm trong repo.

## Dò dữ liệu

Làm đủ năm bước trước khi dịch câu nào. Mỗi bước có điều kiện xong riêng.

1. **Tìm kho chữ.** Liệt kê các file `.db` cùng bảng và cột của chúng (`sqlite_master`). Xong khi biết bảng nào chứa phụ đề, bảng nào chứa chuỗi giao diện, và cột nào ứng với từng ngôn ngữ.
2. **Định vị bằng mắt.** Nhờ người dùng đọc một câu đang hiện trên màn hình, rồi tìm đúng câu đó trong các bảng. Xong khi câu ấy chỉ khớp với một bảng. Lý do: Serena Villa có 92 file `Scene1_*.db` giống phụ đề nhưng game không hiển thị; bảng thật là `SceneSubtitle.db`.
3. **Sao lưu nguyên thư mục MDB** vào `backup_mdb_pristine/` và ghi sha256 từng file. Mọi lần vá về sau dựng lại từ bản này.
4. **Thử tải đè.** Sửa một câu, mở game, tắt game, so sha256. Xong khi biết game giữ nguyên file đã sửa hay tải lại. File phiên bản của game (Serena Villa: `devhack_mdb_versions.json`, mỗi bảng có `seq` và `sha256`) cho biết khi nào máy chủ phát bản mới. Khi `seq` tăng, làm mới `backup_mdb_pristine` từ bản mới rồi vá lại.
5. **Thử font** bằng một câu tiếng Việt có đủ dấu. Xong khi người dùng xác nhận trên màn hình (ảnh chụp).

**Ô ngôn ngữ:** đặt tiếng Việt vào cột của một ngôn ngữ người dùng không dùng, giữ nguyên tiếng Anh, và đổi nhãn trong bảng chọn ngôn ngữ. Serena Villa dùng `ScriptID` (Indonesia), nhãn ở String 1705 "TIẾNG VIỆT". Câu chưa dịch lấy bản tiếng Anh, để không bao giờ hiện ngôn ngữ cũ.

## Dịch và vá

| Việc | Script |
|---|---|
| Xuất phụ đề và đồ thị câu chuyện ra cấu trúc `story_translate.py` đọc | `scripts/serena_extract.py --mdb <backup> --chapter-json <dir> --out <work> --chapters 1 2` |
| Sổ tay cốt truyện, nháp, tự soát | `scripts/story_translate.py --chapter N --source-lang ko --ref-dir <work>/extracted_srt_en ...` |
| Soát xưng hô | `scripts/speaker_check.py`, `scripts/vi_address_lint.py` |
| Đóng gói cho người duyệt độc lập | `scripts/review_pack.py --max-chars 70000 ...` |
| Vá (dựng lại từ bản gốc, bỏ qua cảnh lệch bản Hàn) | `scripts/serena_patch.py --pristine <backup> --mdb <LocalLow MDB> --final <final> --strings strings_vi.json` |

Chạy vá thử vào một bản sao MDB trước. Số câu nó báo phải bằng số dòng phụ đề nguồn. Lệch thì tìm câu nguồn rỗng hoặc cảnh bị bỏ qua, rồi sửa xong mới vá thật.

## Dữ liệu lối chơi

Điểm tình cảm, điều kiện mở kết và phần thưởng cũng là bảng thường trong MDB. `serena_patch.py` không động tới chúng. Những gì đã kiểm chứng ở Serena Villa:

- `Character.db`: điểm khởi đầu và điểm tối đa của từng nhân vật. `Chapter.db`: điểm tối đa đạt được sau mỗi chương. `ChapterCondition.db`: ngưỡng điểm mở từng kết. Tên nhân vật nằm trong `String.db`, khoá là mã nhân vật.
- `EpisodeReward.db`: điểm (RewardType 4 = Favor, 5 = BigFavor) chỉ được cộng khi video chạy qua `ConditionValue` giây. Bấm tua trước mốc đó thì log ghi `미도달 보상` và điểm bị mất.
- Điểm có vẻ được tính lại từ lịch sử tuyến đường đã lưu (theo tên hàm trong metadata: `GetFavorRouteHistory`, `EvaluateFavorUntilChapter`). Chơi lại một đoạn ở bản đồ chương không chắc làm điểm tăng. File lưu `SteamSaveDir/user_data.sav` bị mã hoá (ACTk), nên chưa đọc được điểm thật.
