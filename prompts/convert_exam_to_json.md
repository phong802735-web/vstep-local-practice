# Hướng dẫn chuyển đổi đề thi VSTEP sang JSON chuẩn

Hãy chuyển đề thi VSTEP gốc thành đúng **một** đối tượng JSON duy nhất khớp lược đồ dưới đây (không bọc thêm văn bản giải thích):

- `metadata`: `id` (chỉ gồm `A-Z`, `a-z`, `0-9`, `_`, `-`), `title`, `description`
- `listening`: `time_limit_sec` (2400), `audio_file` (tên tệp trong `exams/audio/`), `parts` (mảng 3 phần: Part 1 thông báo, Part 2 hội thoại, Part 3 bài giảng; mỗi câu gồm `id`, `question`, `options` có đủ 4 khóa `A`, `B`, `C`, `D`, `answer`, `explanation`)
- `reading`: `time_limit_sec` (3600), `passages` (mảng 4 bài đọc; mỗi bài gồm `id`, `title`, `content`, `questions` có cấu trúc giống Listening)
- `writing`: `time_limit_sec` (3600), `task1` (`prompt`, `min_words`: 120, `weight`: 0.333), `task2` (`prompt`, `min_words`: 250, `weight`: 0.667)
- `speaking`: `time_limit_sec` (720), `part1` (`prep_sec`: 0, `speak_sec`: 180, `topics`), `part2` (`prep_sec`: 60, `speak_sec`: 180, `situation`, `options`), `part3` (`prep_sec`: 60, `speak_sec`: 240, `topic`, `mindmap_points`, `follow_up_questions`)

Sau khi xuất tệp `.json`, chạy kiểm tra trước khi nhập:

```bash
.venv/bin/python scripts/validate_exam.py exams/<ten_de>.json
```
