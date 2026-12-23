const sessionBarEl = document.getElementById("session-bar");
const sessionUserNameEl = document.getElementById("session-user-name");
const sessionUserMetaEl = document.getElementById("session-user-meta");
const sessionQuotaEl = document.getElementById("session-quota");
const sessionQuotaNoteEl = document.getElementById("session-quota-note");
const adminLinkEl = document.getElementById("admin-link");
const logoutBtnEl = document.getElementById("logout-btn");

const authGateEl = document.getElementById("auth-gate");
const authAlertEl = document.getElementById("auth-alert");
const authRequestFormEl = document.getElementById("auth-request-form");
const authSubmitBtnEl = document.getElementById("auth-submit-btn");
const authCapacityInfoEl = document.getElementById("auth-capacity-info");

const pendingGateEl = document.getElementById("pending-gate");
const pendingUserLabelEl = document.getElementById("pending-user-label");
const verificationCodeDisplayEl = document.getElementById("verification-code-display");
const pendingCancelBtnEl = document.getElementById("pending-cancel-btn");

const mainAppEl = document.getElementById("main-app");
const settingsCardEl = document.getElementById("settings-card");
const importCardEl = document.getElementById("import-card");

const examCountEl = document.getElementById("exam-count");
const examListEl = document.getElementById("exam-list");
const historyCountEl = document.getElementById("history-count");
const historyListEl = document.getElementById("history-list");
const settingsFormEl = document.getElementById("settings-form");
const settingsStatusEl = document.getElementById("settings-status");
const saveBtnEl = document.getElementById("save-btn");
const testBtnEl = document.getElementById("test-btn");
const testResultEl = document.getElementById("test-result");
const testResultTitleEl = document.getElementById("test-result-title");
const testElapsedEl = document.getElementById("test-elapsed");
const testResultBodyEl = document.getElementById("test-result-body");

const importStatusEl = document.getElementById("import-status");
const importExamFileEl = document.getElementById("import-exam-file");
const importExamBtnEl = document.getElementById("import-exam-btn");
const uploadAudioFileEl = document.getElementById("upload-audio-file");
const uploadAudioBtnEl = document.getElementById("upload-audio-btn");

let pendingPollId = null;

const MODE_LABELS = {
  full: "Đủ 4 kỹ năng",
  listening: "Nghe",
  reading: "Đọc",
  writing: "Viết",
  speaking: "Nói",
};

function stopPendingPoll() {
  if (pendingPollId) {
    clearInterval(pendingPollId);
    pendingPollId = null;
  }
}

function startPendingPoll() {
  if (pendingPollId) return;
  pendingPollId = setInterval(async () => {
    try {
      const res = await fetch("/api/auth/me");
      if (!res.ok) return;
      const me = await res.json();
      if (me.status !== "pending") {
        stopPendingPoll();
        applyAuthState(me);
      }
    } catch {
      // retry next tick
    }
  }, 3000);
}

function applyAuthState(me) {
  // 1. Personal mode (backward compatible M1-M4)
  if (!me.group_mode) {
    stopPendingPoll();
    authGateEl.classList.add("hidden");
    pendingGateEl.classList.add("hidden");
    sessionBarEl.classList.add("hidden");
    mainAppEl.classList.remove("hidden");
    settingsCardEl.classList.remove("hidden");
    importCardEl.classList.remove("hidden");
    loadExams();
    loadSubmissions();
    loadSettings();
    return;
  }

  // 2. Group mode: pending
  if (me.status === "pending" && !me.is_admin) {
    authGateEl.classList.add("hidden");
    mainAppEl.classList.add("hidden");
    sessionBarEl.classList.add("hidden");
    pendingGateEl.classList.remove("hidden");
    pendingUserLabelEl.textContent = `${me.full_name} — MSSV: ${me.student_id}`;
    verificationCodeDisplayEl.textContent = me.verification_code || "----";
    startPendingPoll();
    return;
  }

  // 3. Group mode: not approved (none / rejected / revoked)
  if (me.status !== "approved" && !me.is_admin) {
    stopPendingPoll();
    pendingGateEl.classList.add("hidden");
    mainAppEl.classList.add("hidden");
    sessionBarEl.classList.add("hidden");
    authGateEl.classList.remove("hidden");
    authCapacityInfoEl.textContent =
      `Số học viên đang hoạt động: ${me.active_users_count ?? 0}/${me.max_active_users ?? 8}`;

    if (me.status === "rejected") {
      authAlertEl.textContent = "Yêu cầu trước đó của bạn đã bị từ chối. Vui lòng gửi lại hoặc liên hệ quản trị viên.";
      authAlertEl.classList.remove("hidden");
    } else if (me.status === "revoked") {
      authAlertEl.textContent = "Quyền truy cập của bạn đã bị thu hồi. Vui lòng gửi yêu cầu mới nếu cần tiếp tục.";
      authAlertEl.classList.remove("hidden");
    } else {
      authAlertEl.classList.add("hidden");
    }
    return;
  }

  // 4. Group mode: approved student or Admin
  stopPendingPoll();
  authGateEl.classList.add("hidden");
  pendingGateEl.classList.add("hidden");
  mainAppEl.classList.remove("hidden");
  sessionBarEl.classList.remove("hidden");

  sessionUserNameEl.textContent = me.full_name || (me.is_admin ? "Quản trị viên" : "Học viên");
  sessionUserMetaEl.textContent = me.is_admin
    ? "Quyền quản trị (Admin)"
    : `MSSV: ${me.student_id}`;

  const q = me.remaining_quota || {};
  const lim = me.daily_limits || { writing: 8, speaking: 10 };
  const wRem = q.writing ?? 0;
  const sRem = q.speaking ?? 0;

  sessionQuotaEl.className = "quota-pill";
  if (me.is_admin) {
    sessionQuotaEl.textContent = "AI: Không giới hạn (Admin)";
    if (sessionQuotaNoteEl) sessionQuotaNoteEl.classList.add("hidden");
  } else {
    sessionQuotaEl.textContent = `Writing: ${wRem}/${lim.writing} · Speaking: ${sRem}/${lim.speaking} (đặt lại 00:00)`;
    if (wRem === 0 || sRem === 0) {
      sessionQuotaEl.classList.add("quota-empty");
      if (sessionQuotaNoteEl) {
        sessionQuotaNoteEl.className = "quota-note quota-empty-note";
        sessionQuotaNoteEl.textContent =
          "Đã hết lượt chấm AI cho kỹ năng này hôm nay. Luyện Nghe/Đọc và lưu bài mới vẫn dùng bình thường.";
      }
    } else if (wRem <= 2 || sRem <= 2) {
      sessionQuotaEl.classList.add("quota-warn");
      if (sessionQuotaNoteEl) {
        sessionQuotaNoteEl.className = "quota-note";
        sessionQuotaNoteEl.textContent =
          "Hạn mức giúp chia sẻ công bằng CPU máy lab — hãy đọc kỹ nhận xét trước khi chấm lại.";
      }
    } else if (sessionQuotaNoteEl) {
      sessionQuotaNoteEl.className = "quota-note";
      sessionQuotaNoteEl.textContent =
        "Hạn mức giúp chia sẻ công bằng CPU máy lab — hãy đọc kỹ nhận xét trước khi chấm lại.";
    }
  }

  if (me.is_admin) {
    adminLinkEl.classList.remove("hidden");
    settingsCardEl.classList.remove("hidden");
    importCardEl.classList.remove("hidden");
    loadSettings();
  } else {
    adminLinkEl.classList.add("hidden");
    settingsCardEl.classList.add("hidden");
    importCardEl.classList.add("hidden");
  }

  loadExams();
  loadSubmissions();
}

async function doLogout() {
  stopPendingPoll();
  await fetch("/api/auth/logout", { method: "POST" });
  await fetch("/api/admin/logout", { method: "POST" });
  window.location.reload();
}

if (logoutBtnEl) logoutBtnEl.addEventListener("click", doLogout);
if (pendingCancelBtnEl) pendingCancelBtnEl.addEventListener("click", doLogout);

if (authRequestFormEl) {
  authRequestFormEl.addEventListener("submit", async (event) => {
    event.preventDefault();
    authSubmitBtnEl.disabled = true;
    authAlertEl.classList.add("hidden");
    try {
      const full_name = document.getElementById("auth-full-name").value.trim();
      const student_id = document.getElementById("auth-student-id").value.trim();
      const res = await fetch("/api/auth/request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ full_name, student_id }),
      });
      const data = await res.json();
      if (!res.ok) {
        authAlertEl.textContent = data.detail || `Lỗi HTTP ${res.status}`;
        authAlertEl.classList.remove("hidden");
        return;
      }
      applyAuthState({
        group_mode: true,
        is_admin: false,
        status: data.status,
        full_name: data.full_name,
        student_id: data.student_id,
        verification_code: data.verification_code,
      });
    } catch (err) {
      authAlertEl.textContent = `Lỗi kết nối: ${err.message}`;
      authAlertEl.classList.remove("hidden");
    } finally {
      authSubmitBtnEl.disabled = false;
    }
  });
}

function readFormSettings() {
  return {
    provider: document.getElementById("provider").value,
    base_url: document.getElementById("base_url").value.trim(),
    api_key: document.getElementById("api_key").value,
    model_name: document.getElementById("model_name").value.trim(),
    whisper_model: document.getElementById("whisper_model").value || "base.en",
    num_thread: Number(document.getElementById("num_thread").value) || 8,
    force_cpu: document.getElementById("force_cpu").checked,
  };
}

function fillFormSettings(data) {
  document.getElementById("provider").value = data.provider || "ollama";
  document.getElementById("base_url").value = data.base_url || "http://localhost:11434";
  document.getElementById("api_key").value = data.api_key || "";
  document.getElementById("model_name").value = data.model_name || "qwen2.5:7b";
  document.getElementById("whisper_model").value = data.whisper_model || "base.en";
  document.getElementById("num_thread").value = data.num_thread ?? 8;
  document.getElementById("force_cpu").checked = Boolean(data.force_cpu);
}

function createModeLink(examId, mode, label, isPrimary = false) {
  const link = document.createElement("a");
  link.href = `/exam.html?exam_id=${encodeURIComponent(examId)}&mode=${encodeURIComponent(mode)}`;
  link.className = isPrimary ? "btn-link btn-link-primary" : "btn-link btn-link-outline";
  link.textContent = label;
  return link;
}

async function loadExams() {
  try {
    const res = await fetch("/api/exams");
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const d = await res.json();
        msg = d.detail || msg;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    const exams = await res.json();
    examCountEl.textContent = `${exams.length} đề thi`;

    if (exams.length === 0) {
      examListEl.innerHTML = '<p class="muted">Chưa có đề thi hợp lệ trong thư mục exams/.</p>';
      return;
    }

    examListEl.innerHTML = "";
    exams.forEach((exam) => {
      const item = document.createElement("div");
      item.className = "exam-item";
      item.dataset.id = exam.id;

      const title = document.createElement("h3");
      title.textContent = exam.title;

      const specs = document.createElement("div");
      specs.className = "exam-specs";
      ["Nghe: 35", "Đọc: 40", "Viết: 2", "Nói: 3"].forEach((label) => {
        const chip = document.createElement("span");
        chip.className = "spec-chip";
        chip.textContent = label;
        specs.appendChild(chip);
      });

      const modes = document.createElement("div");
      modes.className = "mode-buttons";
      const fullBtn = createModeLink(exam.id, "full", "Thi đủ 4 kỹ năng", true);
      fullBtn.classList.add("btn-link-full");
      modes.appendChild(fullBtn);

      const skillGrid = document.createElement("div");
      skillGrid.className = "mode-skills-grid";
      skillGrid.appendChild(createModeLink(exam.id, "listening", "Luyện Nghe"));
      skillGrid.appendChild(createModeLink(exam.id, "reading", "Luyện Đọc"));
      skillGrid.appendChild(createModeLink(exam.id, "writing", "Luyện Viết"));
      skillGrid.appendChild(createModeLink(exam.id, "speaking", "Luyện Nói"));
      modes.appendChild(skillGrid);

      item.appendChild(title);
      item.appendChild(specs);
      item.appendChild(modes);
      examListEl.appendChild(item);
    });
  } catch (err) {
    examCountEl.textContent = "Lỗi tải";
    examListEl.innerHTML = `<p class="muted">Không thể tải danh sách đề thi: ${err.message}</p>`;
  }
}

async function loadSubmissions() {
  try {
    const res = await fetch("/api/submissions");
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const items = await res.json();
    historyCountEl.textContent = `${items.length} bài nộp`;

    if (items.length === 0) {
      historyListEl.innerHTML = '<p class="muted">Chưa có bài nộp nào. Hãy chọn một đề thi ở trên để bắt đầu.</p>';
      return;
    }

    const wrap = document.createElement("div");
    wrap.className = "history-table-wrap";

    const table = document.createElement("table");
    table.className = "history-table";
    table.innerHTML = `
      <thead>
        <tr>
          <th>Thời gian</th>
          <th>Đề thi</th>
          <th>Chế độ</th>
          <th>Nghe</th>
          <th>Đọc</th>
          <th>Viết / Nói</th>
          <th></th>
        </tr>
      </thead>
      <tbody></tbody>
    `;
    const tbody = table.querySelector("tbody");

    items.forEach((sub) => {
      const tr = document.createElement("tr");
      const timeStr = (sub.submitted_at || "").replace("T", " ");
      const modeLabel = MODE_LABELS[sub.mode] || sub.mode;
      const listeningText = sub.listening_included
        ? `${sub.listening_correct}/${sub.listening_total} (${sub.listening_score_10}/10)`
        : "—";
      const readingText = sub.reading_included
        ? `${sub.reading_correct}/${sub.reading_total} (${sub.reading_score_10}/10)`
        : "—";

      const writingWords = (sub.writing_task1_words || 0) + (sub.writing_task2_words || 0);
      const spkCount = (sub.speaking_parts_uploaded || []).length;
      const wsInfo = [];
      let allDone = true;

      if (sub.writing_status === "completed" && sub.writing_score_10 !== null && sub.writing_score_10 !== undefined) {
        wsInfo.push(`Viết: ${sub.writing_score_10}/10`);
      } else if (sub.writing_status === "queued") {
        wsInfo.push("Viết: Đang chờ");
        allDone = false;
      } else if (sub.writing_status === "grading") {
        wsInfo.push("Viết: Đang chấm");
        allDone = false;
      } else if (sub.writing_status === "error") {
        wsInfo.push("Viết: Lỗi AI");
        allDone = false;
      } else if (sub.writing_status === "pending_ai_grading") {
        wsInfo.push(`Viết: ${writingWords} từ`);
        allDone = false;
      }

      if (sub.speaking_status === "completed" && sub.speaking_score_10 !== null && sub.speaking_score_10 !== undefined) {
        wsInfo.push(`Nói: ${sub.speaking_score_10}/10`);
      } else if (sub.speaking_status === "queued") {
        wsInfo.push("Nói: Đang chờ");
        allDone = false;
      } else if (sub.speaking_status === "grading") {
        wsInfo.push("Nói: Đang chấm");
        allDone = false;
      } else if (sub.speaking_status === "error") {
        wsInfo.push("Nói: Lỗi AI");
        allDone = false;
      } else if (spkCount > 0 || sub.speaking_status === "pending_ai_grading") {
        wsInfo.push(`Nói: ${spkCount} tệp`);
        allDone = false;
      }

      const tdTime = document.createElement("td");
      tdTime.textContent = timeStr || sub.submission_id;

      const tdExam = document.createElement("td");
      tdExam.textContent = sub.exam_title || sub.exam_id;
      if (sub.owner_name) {
        const ow = document.createElement("div");
        ow.className = "exam-meta";
        ow.textContent = sub.owner_name;
        tdExam.appendChild(ow);
      }

      const tdMode = document.createElement("td");
      tdMode.textContent = modeLabel;

      const tdL = document.createElement("td");
      tdL.textContent = listeningText;

      const tdR = document.createElement("td");
      tdR.textContent = readingText;

      const tdWS = document.createElement("td");
      if (wsInfo.length > 0) {
        const pill = document.createElement("span");
        pill.className = allDone ? "status-pill ok" : "status-pill";
        pill.textContent = wsInfo.join(" • ");
        tdWS.appendChild(pill);
      } else {
        tdWS.textContent = "—";
      }

      const tdAction = document.createElement("td");
      const viewLink = document.createElement("a");
      viewLink.href = `/exam.html?submission_id=${encodeURIComponent(sub.submission_id)}`;
      viewLink.className = "btn-link btn-link-outline";
      viewLink.textContent = "Xem kết quả";
      tdAction.appendChild(viewLink);

      tr.append(tdTime, tdExam, tdMode, tdL, tdR, tdWS, tdAction);
      tbody.appendChild(tr);
    });

    wrap.appendChild(table);
    historyListEl.innerHTML = "";
    historyListEl.appendChild(wrap);
  } catch (err) {
    historyCountEl.textContent = "Lỗi tải";
    historyListEl.innerHTML = `<p class="muted">Không thể tải lịch sử bài nộp: ${err.message}</p>`;
  }
}

async function loadSettings() {
  try {
    const res = await fetch("/api/settings");
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();
    fillFormSettings(data);
    settingsStatusEl.textContent = "Đã tải cấu hình.";
  } catch (err) {
    settingsStatusEl.textContent = `Lỗi tải cấu hình: ${err.message}`;
  }
}

if (importExamBtnEl) {
  importExamBtnEl.addEventListener("click", async () => {
    const file = importExamFileEl.files && importExamFileEl.files[0];
    if (!file) {
      importStatusEl.textContent = "Vui lòng chọn tệp JSON đề thi.";
      return;
    }
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const res = await fetch("/api/exams/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(parsed),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      importStatusEl.textContent = `Đã nhập đề thi '${data.exam_id}'.`;
      importExamFileEl.value = "";
      loadExams();
    } catch (err) {
      importStatusEl.textContent = `Lỗi nhập đề thi: ${err.message}`;
    }
  });
}

if (uploadAudioBtnEl) {
  uploadAudioBtnEl.addEventListener("click", async () => {
    const file = uploadAudioFileEl.files && uploadAudioFileEl.files[0];
    if (!file) {
      importStatusEl.textContent = "Vui lòng chọn tệp âm thanh.";
      return;
    }
    try {
      const fd = new FormData();
      fd.append("file", file, file.name);
      const res = await fetch("/api/audio/upload", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      importStatusEl.textContent = `Đã tải lên '${data.filename}' (${Math.round(data.size_bytes / 1024)} KB).`;
      uploadAudioFileEl.value = "";
    } catch (err) {
      importStatusEl.textContent = `Lỗi tải âm thanh: ${err.message}`;
    }
  });
}

settingsFormEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  saveBtnEl.disabled = true;
  settingsStatusEl.textContent = "Đang lưu...";
  try {
    const payload = readFormSettings();
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errText = await res.text();
      throw new Error(`HTTP ${res.status}: ${errText}`);
    }
    const saved = await res.json();
    fillFormSettings(saved);
    settingsStatusEl.textContent = "Đã lưu cấu hình thành công.";
  } catch (err) {
    settingsStatusEl.textContent = `Lỗi lưu cấu hình: ${err.message}`;
  } finally {
    saveBtnEl.disabled = false;
  }
});

testBtnEl.addEventListener("click", async () => {
  testBtnEl.disabled = true;
  testResultEl.className = "test-result";
  testResultTitleEl.textContent = "Đang kiểm tra kết nối AI...";
  testElapsedEl.textContent = "Đang chạy";
  testResultBodyEl.textContent = "Vui lòng chờ phản hồi (có thể mất vài chục giây nếu chạy trên CPU).";

  try {
    const payload = readFormSettings();
    const res = await fetch("/api/test-llm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    testElapsedEl.textContent = `${data.elapsed_sec ?? "?"} giây`;

    if (data.ok) {
      testResultEl.className = "test-result success";
      testResultTitleEl.textContent = "Kết nối AI thành công";
    } else {
      testResultEl.className = "test-result error";
      testResultTitleEl.textContent = "Kết nối AI thất bại";
    }
    testResultBodyEl.textContent = JSON.stringify(data, null, 2);
  } catch (err) {
    testResultEl.className = "test-result error";
    testResultTitleEl.textContent = "Lỗi gọi API kiểm tra";
    testElapsedEl.textContent = "—";
    testResultBodyEl.textContent = err.message;
  } finally {
    testBtnEl.disabled = false;
  }
});

async function bootstrap() {
  try {
    const res = await fetch("/api/auth/me");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const me = await res.json();
    applyAuthState(me);
  } catch {
    applyAuthState({ group_mode: false, status: "approved", is_admin: false });
  }
}

bootstrap();
