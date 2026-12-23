# Phòng luyện thi VSTEP (Mã nguồn mở, chạy cục bộ)

Ứng dụng mô phỏng phòng thi VSTEP 4 kỹ năng (Nghe, Đọc, Viết, Nói) chạy hoàn toàn trên máy cá nhân hoặc máy chủ với **100% suy luận CPU**. Đáp ứng nhu cầu rèn luyện cá nhân hoặc nhóm nhỏ.

## Kiến trúc chính
- **Backend:** FastAPI (`backend/`), tự động chấm trắc nghiệm Nghe/Đọc, lưu bài nộp nguyên tử (`data/submissions/`), quản lý hàng đợi chấm AI tuần tự (`Semaphore=1`) và chế độ nhóm kín có kiểm duyệt thủ công (`/admin.html`).
- **Frontend:** HTML/CSS/Vanilla JS thuần (`frontend/`), không cần Node.js hay React.
- **Chấm Writing & Speaking (AI cục bộ):** Ollama chạy mô hình `qwen2.5:7b` (`num_thread: 4`, `force_cpu: true`, read timeout `900s`).
- **Chép lời Speaking (STT):** `faster-whisper` (`base.en`, `int8`, chạy trên CPU) kèm đo chỉ số độ trôi chảy (`wpm`, khoảng lặng `> 0.8s`, từ có xác suất nhận diện thấp).

## Cài đặt và chạy nhanh trên CPU

1. Tạo môi trường ảo và cài thư viện:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   chmod +x start.sh start_ollama.sh
   ```

2. Tải và khởi chạy Ollama thuần CPU ở một cửa sổ Terminal riêng (mặc định `qwen2.5:7b`, 4 luồng CPU):
   ```bash
   ./start_ollama.sh
   # Ở terminal khác (chỉ cần chạy 1 lần nếu chưa có mô hình):
   ollama pull qwen2.5:7b
   ```

3. Khởi chạy ứng dụng web:
   - **Chế độ cá nhân (mặc định):**
     ```bash
     ./start.sh
     ```
     Mở trình duyệt tại `http://127.0.0.1:8000/`.
   - **Chế độ nhóm kín (có kiểm duyệt tay):** tham khảo `.env.example`:
     ```bash
     VSTEP_GROUP_MODE=true VSTEP_ADMIN_PASSWORD='mat_khau_manh_it_nhat_8_ky_tu' ./start.sh
     ```
     Trang quản trị: `http://127.0.0.1:8000/admin.html`.

4. Thêm đề thi của riêng bạn: đặt tệp `.json` vào `exams/` (theo đúng lược đồ `exams/sample_exam_schema.json`) và kiểm tra trước bằng:
   ```bash
   .venv/bin/python scripts/validate_exam.py exams/<ten_de>.json
   ```

## Chạy trên Windows

1. Tạo môi trường ảo và cài thư viện (chỉ làm 1 lần trong PowerShell):
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```

2. **Cách 1 — Dùng tệp `.bat` có sẵn:**
   - Mở cửa sổ 1, nhấp đúp `start_ollama.bat` (hoặc chạy `.\start_ollama.bat`). Lần đầu tải mô hình bằng lệnh `ollama pull qwen2.5:7b` ở một cửa sổ khác.
   - Mở cửa sổ 2, chạy `.\start.bat` (mặc định chế độ cá nhân tại `http://127.0.0.1:8000/`).
   - Muốn bật chế độ nhóm kín trên CMD:
     ```bat
     set VSTEP_GROUP_MODE=true
     set VSTEP_ADMIN_PASSWORD=mat_khau_manh_it_nhat_8_ky_tu
     start.bat
     ```

3. **Cách 2 — Chạy tay bằng PowerShell:**
   - Cửa sổ 1 (Ollama thuần CPU):
     ```powershell
     $env:CUDA_VISIBLE_DEVICES = ""
     $env:OLLAMA_HOST = "127.0.0.1:11434"
     $env:OLLAMA_NUM_PARALLEL = "1"
     $env:OMP_NUM_THREADS = "4"
     $env:OPENBLAS_NUM_THREADS = "4"
     ollama serve
     ```
   - Cửa sổ 2 (Ứng dụng web):
     ```powershell
     .venv\Scripts\Activate.ps1
     uvicorn backend.main:app --host 127.0.0.1 --port 8000
     ```
   - Để bật chế độ nhóm kín trong PowerShell, đặt thêm `$env:VSTEP_GROUP_MODE = "true"` và `$env:VSTEP_ADMIN_PASSWORD = "mat_khau_manh_it_nhat_8_ky_tu"` trước khi chạy `uvicorn`.

## Hạn chế đã biết
- Điểm và nhận xét từ mô hình cục bộ `qwen2.5:7b` **chỉ mang tính tham khảo** (có thể hơi khắt khe ở tiêu chí Grammar hoặc đôi khi bắt nhầm cặp từ đồng nghĩa tương đương dù đã có bộ lọc hậu kỳ).
- `faster-whisper` có thể nghe nhầm các từ phát âm mờ, dính từ hoặc bị nhiễu micro; danh sách từ độ tin cậy thấp chỉ là chỉ báo gián tiếp, không thay thế đánh giá phát âm trực tiếp của giáo viên.
- Tốc độ chấm Writing/Speaking trên CPU (`num_thread: 4`) có thể mất vài phút cho mỗi bài ( có thể điều chỉnh lại nếu máy tính đủ mạnh ), do đó ứng dụng mặc định dùng hàng đợi tuần tự và read timeout `900s`.
