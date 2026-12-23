const SKILL_NAMES = {
  listening: "Nghe (Listening)",
  reading: "Đọc (Reading)",
  writing: "Viết (Writing)",
  speaking: "Nói (Speaking)",
};

const SKILL_SHORT = {
  listening: "Nghe",
  reading: "Đọc",
  writing: "Viết",
  speaking: "Nói",
};

const ALL_SKILLS = ["listening", "reading", "writing", "speaking"];
const SPEAKING_PARTS = ["part1", "part2", "part3"];

const params = new URLSearchParams(window.location.search);
const examIdParam = params.get("exam_id");
const modeParam = params.get("mode") || "full";
const submissionIdParam = params.get("submission_id");

const state = {
  exam: null,
  examId: examIdParam || "",
  mode: ALL_SKILLS.includes(modeParam) ? modeParam : "full",
  skillSequence: [],
  currentSkillIndex: 0,
  remainingSec: 0,
  mainTimerId: null,
  isSubmitting: false,

  // Listening audio (1 play only)
  audioStarted: false,
  audioEnded: false,

  // Answers
  listeningAnswers: {},
  readingAnswers: {},
  activePassageIdx: 0,
  writingAnswers: { task1: "", task2: "" },
  draftIntervalId: null,

  // Speaking
  activeSpeakingPart: "part1",
  speakingPhase: "idle", // idle | prep | speak | done
  speakingPhaseSec: 0,
  speakingTimerId: null,
  mediaRecorder: null,
  mediaStream: null,
  recordedChunks: [],
  speakingFiles: { part1: null, part2: null, part3: null }, // { file: File|Blob, filename: string, url: string }
  recordingPart: null,

  // Results & AI background polling
  activeSubmissionId: submissionIdParam || "",
  pollIntervalId: null,
  pollWaitTimerId: null,
  pollElapsedSec: 0,
  lastRecord: null,
  authInfo: { group_mode: false, is_admin: false, remaining_quota: {}, daily_limits: {} },
  quotaMessages: { writing: "", speaking: "" },
};

// DOM references
const examTitleEl = document.getElementById("exam-title");
const skillBadgeEl = document.getElementById("skill-badge");
const skillStepsEl = document.getElementById("skill-steps");
const timerBoxEl = document.getElementById("timer-box");
const timerDisplayEl = document.getElementById("timer-display");
const primaryActionBtn = document.getElementById("primary-action-btn");

const loadingView = document.getElementById("loading-view");
const errorView = document.getElementById("error-view");
const errorMessageEl = document.getElementById("error-message");

const sectionEls = {
  listening: document.getElementById("section-listening"),
  reading: document.getElementById("section-reading"),
  writing: document.getElementById("section-writing"),
  speaking: document.getElementById("section-speaking"),
  results: document.getElementById("section-results"),
};

// Listening elements
const listeningAudioEl = document.getElementById("listening-audio");
const startAudioBtn = document.getElementById("start-audio-btn");
const audioProgressFill = document.getElementById("audio-progress-fill");
const audioStatusEl = document.getElementById("audio-status");
const audioTimeEl = document.getElementById("audio-time");
const audioVolumeEl = document.getElementById("audio-volume");
const listeningPartsEl = document.getElementById("listening-parts");

// Reading elements
const passageTabsEl = document.getElementById("passage-tabs");
const readingQmapEl = document.getElementById("reading-qmap");
const passageTitleEl = document.getElementById("passage-title");
const passageContentEl = document.getElementById("passage-content");
const readingQuestionsPaneEl = document.getElementById("reading-questions-pane");

// Writing elements
const task1Editor = document.getElementById("task1-editor");
const task2Editor = document.getElementById("task2-editor");
const task1WordCountEl = document.getElementById("task1-wordcount");
const task2WordCountEl = document.getElementById("task2-wordcount");
const draftStatusEl = document.getElementById("draft-status");

// Speaking elements
const speakingTabsEl = document.getElementById("speaking-tabs");
const speakingPhaseLabelEl = document.getElementById("speaking-phase-label");
const speakingPhaseTimerEl = document.getElementById("speaking-phase-timer");
const speakingStartBtn = document.getElementById("speaking-start-btn");
const speakingSkipBtn = document.getElementById("speaking-skip-btn");
const speakingCardEl = document.getElementById("speaking-card");
const recDotEl = document.getElementById("rec-dot");
const recStatusTextEl = document.getElementById("rec-status-text");
const manualRecBtn = document.getElementById("manual-rec-btn");
const speakingUploadInput = document.getElementById("speaking-upload-input");
const speakingPreviewWrap = document.getElementById("speaking-preview-wrap");
const speakingPreviewLabel = document.getElementById("speaking-preview-label");
const speakingPreviewAudio = document.getElementById("speaking-preview-audio");

function formatTime(sec) {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor(safe / 60);
  const s = safe % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function countWords(text) {
  const trimmed = (text || "").trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

function showSection(name) {
  loadingView.classList.add("hidden");
  errorView.classList.add("hidden");
  Object.entries(sectionEls).forEach(([key, el]) => {
    el.classList.toggle("hidden", key !== name);
  });
}

function showError(msg) {
  loadingView.classList.add("hidden");
  Object.values(sectionEls).forEach((el) => el.classList.add("hidden"));
  errorMessageEl.textContent = msg;
  errorView.classList.remove("hidden");
  timerBoxEl.classList.add("hidden");
  primaryActionBtn.classList.add("hidden");
}

function renderSkillSteps() {
  skillStepsEl.innerHTML = "";
  if (state.skillSequence.length <= 1) return;
  state.skillSequence.forEach((skill, idx) => {
    const chip = document.createElement("span");
    chip.className = "step-chip";
    if (idx < state.currentSkillIndex) chip.classList.add("done");
    if (idx === state.currentSkillIndex) chip.classList.add("active");
    chip.textContent = `${idx + 1}. ${SKILL_SHORT[skill]}`;
    skillStepsEl.appendChild(chip);
  });
}

function startMainTimer(limitSec) {
  clearInterval(state.mainTimerId);
  state.remainingSec = Number(limitSec) || 600;
  timerBoxEl.classList.remove("hidden");
  timerDisplayEl.textContent = formatTime(state.remainingSec);
  timerDisplayEl.classList.toggle("urgent", state.remainingSec <= 60);

  state.mainTimerId = setInterval(() => {
    state.remainingSec -= 1;
    timerDisplayEl.textContent = formatTime(Math.max(0, state.remainingSec));
    timerDisplayEl.classList.toggle("urgent", state.remainingSec <= 60);

    if (state.remainingSec <= 0) {
      clearInterval(state.mainTimerId);
      handleAdvanceOrSubmit(true);
    }
  }, 1000);
}

function activateSkill(index) {
  stopSpeakingTimersAndRecording();
  state.currentSkillIndex = index;
  const skill = state.skillSequence[index];
  skillBadgeEl.textContent = SKILL_NAMES[skill];
  renderSkillSteps();

  const isLast = index >= state.skillSequence.length - 1;
  primaryActionBtn.classList.remove("hidden");
  primaryActionBtn.textContent = isLast ? "Nộp bài" : "Hoàn thành phần →";

  showSection(skill);

  const skillSpec = state.exam[skill] || {};
  startMainTimer(skillSpec.time_limit_sec || 600);

  if (skill === "reading") {
    renderReadingPassage(state.activePassageIdx);
  } else if (skill === "speaking") {
    renderSpeakingPart(state.activeSpeakingPart);
  }
}

async function handleAdvanceOrSubmit(autoTriggered = false) {
  if (state.isSubmitting) return;
  const isLast = state.currentSkillIndex >= state.skillSequence.length - 1;

  if (!autoTriggered) {
    const message = isLast
      ? "Bạn có chắc chắn muốn nộp bài thi ngay bây giờ?"
      : "Bạn muốn hoàn thành kỹ năng hiện tại và chuyển sang kỹ năng tiếp theo?";
    if (!window.confirm(message)) return;
  }

  // Stop any active audio or recording cleanly before leaving the section
  await stopRecordingAndWait();
  clearSpeakingTimer();

  if (!isLast) {
    activateSkill(state.currentSkillIndex + 1);
  } else {
    await submitExam();
  }
}

primaryActionBtn.addEventListener("click", () => handleAdvanceOrSubmit(false));

// ===== LISTENING =====
function setupListening() {
  const listening = state.exam.listening || {};
  const audioFile = listening.audio_file || "";
  if (audioFile) {
    listeningAudioEl.src = `/api/audio/${encodeURIComponent(audioFile)}`;
  } else {
    startAudioBtn.disabled = true;
    audioStatusEl.textContent = "Đề thi này chưa có tệp âm thanh.";
  }

  listeningAudioEl.volume = Number(audioVolumeEl.value);
  audioVolumeEl.addEventListener("input", () => {
    listeningAudioEl.volume = Number(audioVolumeEl.value);
  });

  // Khóa tua/tạm dừng: nếu người dùng tìm cách pause khi chưa hết file, tự phát lại
  listeningAudioEl.addEventListener("pause", () => {
    if (state.audioStarted && !state.audioEnded && !state.isSubmitting) {
      listeningAudioEl.play().catch(() => {});
    }
  });

  listeningAudioEl.addEventListener("loadedmetadata", () => {
    audioTimeEl.textContent = `00:00 / ${formatTime(listeningAudioEl.duration)}`;
  });

  listeningAudioEl.addEventListener("timeupdate", () => {
    const dur = listeningAudioEl.duration || 0;
    const cur = listeningAudioEl.currentTime || 0;
    const pct = dur > 0 ? Math.min(100, (cur / dur) * 100) : 0;
    audioProgressFill.style.width = `${pct}%`;
    audioTimeEl.textContent = `${formatTime(cur)} / ${formatTime(dur)}`;
  });

  listeningAudioEl.addEventListener("ended", () => {
    state.audioEnded = true;
    audioProgressFill.style.width = "100%";
    audioStatusEl.textContent = "Đã phát xong âm thanh (chỉ nghe 1 lần).";
  });

  startAudioBtn.addEventListener("click", async () => {
    if (state.audioStarted) return;
    state.audioStarted = true;
    startAudioBtn.disabled = true;
    startAudioBtn.textContent = "Đang phát (1 lần)";
    audioStatusEl.textContent = "Đang phát âm thanh — không thể tua hoặc tạm dừng.";
    try {
      await listeningAudioEl.play();
    } catch (err) {
      audioStatusEl.textContent = `Không thể phát âm thanh: ${err.message}`;
    }
  });

  listeningPartsEl.innerHTML = "";
  (listening.parts || []).forEach((part) => {
    const card = document.createElement("div");
    card.className = "part-card";

    const h3 = document.createElement("h3");
    h3.textContent = part.title || `Part ${part.part_number}`;
    card.appendChild(h3);

    (part.questions || []).forEach((q) => {
      card.appendChild(buildQuestionCard(q, "listening"));
    });
    listeningPartsEl.appendChild(card);
  });
}

function buildQuestionCard(q, skill) {
  const wrap = document.createElement("div");
  wrap.className = "question-card";
  wrap.id = `qcard-${q.id}`;

  const title = document.createElement("p");
  title.className = "question-title";
  title.textContent = `${q.id}. ${q.question}`;
  wrap.appendChild(title);

  const list = document.createElement("div");
  list.className = "options-list";
  const answerStore = skill === "listening" ? state.listeningAnswers : state.readingAnswers;

  Object.entries(q.options || {}).forEach(([key, text]) => {
    const label = document.createElement("label");
    label.className = "option-item";

    const input = document.createElement("input");
    input.type = "radio";
    input.name = `${skill}_${q.id}`;
    input.value = key;
    input.checked = answerStore[q.id] === key;
    input.addEventListener("change", () => {
      answerStore[q.id] = key;
      if (skill === "reading") {
        renderReadingQuestionMap();
      }
    });

    const span = document.createElement("span");
    span.innerHTML = `<strong>${key}.</strong> `;
    span.appendChild(document.createTextNode(text));

    label.append(input, span);
    list.appendChild(label);
  });

  wrap.appendChild(list);
  return wrap;
}

// ===== READING (SPLIT-SCREEN) =====
function setupReading() {
  const passages = (state.exam.reading || {}).passages || [];
  passageTabsEl.innerHTML = "";
  passages.forEach((p, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tab-btn" + (idx === 0 ? " active" : "");
    btn.textContent = `Passage ${idx + 1}`;
    btn.addEventListener("click", () => renderReadingPassage(idx));
    passageTabsEl.appendChild(btn);
  });
  renderReadingQuestionMap();
}

function renderReadingPassage(idx) {
  const passages = (state.exam.reading || {}).passages || [];
  if (!passages[idx]) return;
  state.activePassageIdx = idx;

  Array.from(passageTabsEl.children).forEach((btn, i) => {
    btn.classList.toggle("active", i === idx);
  });

  const passage = passages[idx];
  passageTitleEl.textContent = passage.title || `Passage ${idx + 1}`;
  passageContentEl.textContent = passage.content || "";
  document.getElementById("reading-passage-pane").scrollTop = 0;

  readingQuestionsPaneEl.innerHTML = "";
  (passage.questions || []).forEach((q) => {
    readingQuestionsPaneEl.appendChild(buildQuestionCard(q, "reading"));
  });
  readingQuestionsPaneEl.scrollTop = 0;

  renderReadingQuestionMap();
}

function renderReadingQuestionMap() {
  const passages = (state.exam.reading || {}).passages || [];
  readingQmapEl.innerHTML = "";
  passages.forEach((p, pIdx) => {
    (p.questions || []).forEach((q) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "qmap-btn";
      if (state.readingAnswers[q.id]) btn.classList.add("answered");
      if (pIdx === state.activePassageIdx) btn.classList.add("current-passage");
      btn.textContent = q.id;
      btn.title = state.readingAnswers[q.id]
        ? `${q.id}: Đã chọn ${state.readingAnswers[q.id]}`
        : `${q.id}: Chưa trả lời`;
      btn.addEventListener("click", () => {
        if (state.activePassageIdx !== pIdx) {
          renderReadingPassage(pIdx);
        }
        const target = document.getElementById(`qcard-${q.id}`);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
      readingQmapEl.appendChild(btn);
    });
  });
}

// ===== WRITING =====
function draftStorageKey(task) {
  return `vstep_draft_${state.examId}_${state.mode}_${task}`;
}

function saveWritingDrafts() {
  try {
    localStorage.setItem(draftStorageKey("task1"), state.writingAnswers.task1);
    localStorage.setItem(draftStorageKey("task2"), state.writingAnswers.task2);
    const now = new Date().toLocaleTimeString("vi-VN");
    draftStatusEl.textContent = `Đã lưu nháp cục bộ lúc ${now}`;
  } catch {
    draftStatusEl.textContent = "Không thể lưu nháp vào localStorage";
  }
}

function clearWritingDrafts() {
  try {
    localStorage.removeItem(draftStorageKey("task1"));
    localStorage.removeItem(draftStorageKey("task2"));
  } catch {
    // ignore
  }
}

function updateWordCountUI(task, minWords) {
  const count = countWords(state.writingAnswers[task]);
  const el = task === "task1" ? task1WordCountEl : task2WordCountEl;
  el.textContent = `${count} / ${minWords} từ`;
  el.classList.toggle("met", count >= minWords);
}

function setupWriting() {
  const writing = state.exam.writing || {};
  const t1 = writing.task1 || { prompt: "", min_words: 120, weight: 0.333 };
  const t2 = writing.task2 || { prompt: "", min_words: 250, weight: 0.667 };

  document.getElementById("task1-prompt").textContent = t1.prompt || "";
  document.getElementById("task1-min-words").textContent = `Tối thiểu: ${t1.min_words} từ`;
  document.getElementById("task1-weight").textContent = `Tỷ trọng: ${(t1.weight * 100).toFixed(1)}%`;

  document.getElementById("task2-prompt").textContent = t2.prompt || "";
  document.getElementById("task2-min-words").textContent = `Tối thiểu: ${t2.min_words} từ`;
  document.getElementById("task2-weight").textContent = `Tỷ trọng: ${(t2.weight * 100).toFixed(1)}%`;

  // Restore saved drafts
  try {
    const saved1 = localStorage.getItem(draftStorageKey("task1"));
    const saved2 = localStorage.getItem(draftStorageKey("task2"));
    if (saved1) state.writingAnswers.task1 = saved1;
    if (saved2) state.writingAnswers.task2 = saved2;
    if (saved1 || saved2) {
      draftStatusEl.textContent = "Đã khôi phục bản nháp từ lần làm trước.";
    }
  } catch {
    // ignore
  }

  task1Editor.value = state.writingAnswers.task1;
  task2Editor.value = state.writingAnswers.task2;
  updateWordCountUI("task1", t1.min_words);
  updateWordCountUI("task2", t2.min_words);

  task1Editor.addEventListener("input", () => {
    state.writingAnswers.task1 = task1Editor.value;
    updateWordCountUI("task1", t1.min_words);
  });

  task2Editor.addEventListener("input", () => {
    state.writingAnswers.task2 = task2Editor.value;
    updateWordCountUI("task2", t2.min_words);
  });

  document.querySelectorAll(".writing-tabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const task = btn.dataset.task;
      document.querySelectorAll(".writing-tabs .tab-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.task === task);
      });
      document.getElementById("writing-task1").classList.toggle("hidden", task !== "task1");
      document.getElementById("writing-task2").classList.toggle("hidden", task !== "task2");
    });
  });

  clearInterval(state.draftIntervalId);
  state.draftIntervalId = setInterval(() => {
    if (state.writingAnswers.task1 || state.writingAnswers.task2) {
      saveWritingDrafts();
    }
  }, 3000);
}

// ===== SPEAKING =====
function clearSpeakingTimer() {
  clearInterval(state.speakingTimerId);
  state.speakingTimerId = null;
}

function stopSpeakingTimersAndRecording() {
  clearSpeakingTimer();
  if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
    state.mediaRecorder.stop();
  }
}

function stopRecordingAndWait() {
  return new Promise((resolve) => {
    if (!state.mediaRecorder || state.mediaRecorder.state !== "recording") {
      resolve();
      return;
    }
    const origStop = state.mediaRecorder.onstop;
    state.mediaRecorder.onstop = (...args) => {
      if (typeof origStop === "function") origStop(...args);
      resolve();
    };
    state.mediaRecorder.stop();
  });
}

function setupSpeaking() {
  speakingTabsEl.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await stopRecordingAndWait();
      clearSpeakingTimer();
      renderSpeakingPart(btn.dataset.spart);
    });
  });

  speakingStartBtn.addEventListener("click", () => startSpeakingPartFlow());
  speakingSkipBtn.addEventListener("click", () => skipSpeakingPhase());
  manualRecBtn.addEventListener("click", () => toggleManualRecording());

  speakingUploadInput.addEventListener("change", (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    const part = state.activeSpeakingPart;
    const prev = state.speakingFiles[part];
    if (prev && prev.url) URL.revokeObjectURL(prev.url);
    const url = URL.createObjectURL(file);
    state.speakingFiles[part] = { file, filename: file.name, url };
    updateSpeakingPreviewUI();
    recStatusTextEl.textContent = `Đã chọn tệp tải lên cho ${part.toUpperCase()}: ${file.name}`;
    speakingUploadInput.value = "";
  });
}

function extractSpeakingText(value) {
  if (typeof value === "string") return value;
  if (value && typeof value === "object") {
    return String(value.text || value.title || value.label || value.topic || value.question || "");
  }
  return value == null ? "" : String(value);
}

function renderSpeakingPart(partName) {
  state.activeSpeakingPart = partName;
  state.speakingPhase = "idle";

  speakingTabsEl.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.spart === partName);
  });

  const speaking = state.exam.speaking || {};
  const spec = speaking[partName] || {};
  speakingCardEl.innerHTML = "";

  const h3 = document.createElement("h3");
  if (partName === "part1") {
    h3.textContent = `Part 1: Social Interaction (Chuẩn bị: ${spec.prep_sec ?? 0}s | Nói: ${spec.speak_sec ?? 180}s)`;
    speakingCardEl.appendChild(h3);

    const topics = Array.isArray(spec.topics) ? spec.topics : [];
    const fallbackList = [];
    topics.forEach((entry, idx) => {
      if (entry && typeof entry === "object" && !Array.isArray(entry)) {
        const block = document.createElement("div");
        block.className = "speaking-topic-block";

        const topicTitle = document.createElement("div");
        topicTitle.className = "speaking-topic-title";
        const headingText = entry.topic || entry.title || `Chủ đề ${idx + 1}`;
        topicTitle.textContent = headingText;
        block.appendChild(topicTitle);

        const qs = Array.isArray(entry.questions) ? entry.questions : [];
        if (qs.length > 0) {
          const ul = document.createElement("ul");
          ul.className = "speaking-list";
          qs.forEach((q) => {
            const li = document.createElement("li");
            li.textContent = extractSpeakingText(q);
            ul.appendChild(li);
          });
          block.appendChild(ul);
        }
        speakingCardEl.appendChild(block);
      } else {
        fallbackList.push(extractSpeakingText(entry));
      }
    });

    if (fallbackList.length > 0) {
      const ul = document.createElement("ul");
      ul.className = "speaking-list";
      fallbackList.forEach((text) => {
        const li = document.createElement("li");
        li.textContent = text;
        ul.appendChild(li);
      });
      speakingCardEl.appendChild(ul);
    }
  } else if (partName === "part2") {
    h3.textContent = `Part 2: Solution Discussion (Chuẩn bị: ${spec.prep_sec ?? 60}s | Nói: ${spec.speak_sec ?? 180}s)`;
    speakingCardEl.appendChild(h3);
    const p = document.createElement("p");
    p.textContent = extractSpeakingText(spec.situation);
    speakingCardEl.appendChild(p);
    const options = Array.isArray(spec.options) ? spec.options : [];
    if (options.length > 0) {
      const ul = document.createElement("ul");
      ul.className = "speaking-list";
      options.forEach((opt) => {
        const li = document.createElement("li");
        li.textContent = extractSpeakingText(opt);
        ul.appendChild(li);
      });
      speakingCardEl.appendChild(ul);
    }
  } else {
    h3.textContent = `Part 3: Topic Development (Chuẩn bị: ${spec.prep_sec ?? 60}s | Nói: ${spec.speak_sec ?? 240}s)`;
    speakingCardEl.appendChild(h3);
    const topicP = document.createElement("p");
    topicP.innerHTML = "<strong>Chủ đề:</strong> ";
    topicP.appendChild(document.createTextNode(extractSpeakingText(spec.topic)));
    speakingCardEl.appendChild(topicP);

    const points = Array.isArray(spec.mindmap_points) ? spec.mindmap_points : [];
    if (points.length > 0) {
      const grid = document.createElement("div");
      grid.className = "mindmap-grid";
      points.forEach((pt) => {
        const node = document.createElement("div");
        node.className = "mindmap-node";
        node.textContent = extractSpeakingText(pt);
        grid.appendChild(node);
      });
      speakingCardEl.appendChild(grid);
    }

    const followUps = (Array.isArray(spec.follow_up_questions) ? spec.follow_up_questions : [])
      .map(extractSpeakingText)
      .filter((s) => s.trim().length > 0);
    if (followUps.length > 0) {
      const sub = document.createElement("h4");
      sub.textContent = "Câu hỏi mở rộng (Follow-up questions):";
      speakingCardEl.appendChild(sub);
      const ul = document.createElement("ul");
      ul.className = "speaking-list";
      followUps.forEach((fq) => {
        const li = document.createElement("li");
        li.textContent = fq;
        ul.appendChild(li);
      });
      speakingCardEl.appendChild(ul);
    }
  }

  speakingPhaseLabelEl.className = "phase-pill";
  speakingPhaseLabelEl.textContent = "Sẵn sàng";
  speakingPhaseTimerEl.textContent = formatTime(spec.prep_sec || spec.speak_sec || 0);
  speakingStartBtn.disabled = false;
  updateSpeakingPreviewUI();
}

function updateSpeakingPreviewUI() {
  const part = state.activeSpeakingPart;
  const saved = state.speakingFiles[part];
  if (saved && saved.url) {
    speakingPreviewWrap.classList.remove("hidden");
    speakingPreviewLabel.textContent = `Bản ghi âm ${part.toUpperCase()}: ${saved.filename}`;
    speakingPreviewAudio.src = saved.url;
  } else {
    speakingPreviewWrap.classList.add("hidden");
    speakingPreviewAudio.removeAttribute("src");
  }
}

function startSpeakingPartFlow() {
  const spec = (state.exam.speaking || {})[state.activeSpeakingPart] || {};
  const prepSec = Number(spec.prep_sec || 0);
  const speakSec = Number(spec.speak_sec || 180);

  clearSpeakingTimer();
  speakingStartBtn.disabled = true;

  if (prepSec > 0) {
    runSpeakingPhase("prep", prepSec, () => runSpeakingPhase("speak", speakSec, finishSpeakingPart));
  } else {
    runSpeakingPhase("speak", speakSec, finishSpeakingPart);
  }
}

function runSpeakingPhase(phase, seconds, onDone) {
  clearSpeakingTimer();
  state.speakingPhase = phase;
  state.speakingPhaseSec = seconds;

  if (phase === "prep") {
    speakingPhaseLabelEl.className = "phase-pill prep";
    speakingPhaseLabelEl.textContent = "Đang chuẩn bị";
  } else {
    speakingPhaseLabelEl.className = "phase-pill speak";
    speakingPhaseLabelEl.textContent = "Đang nói";
    startMicrophoneRecording(state.activeSpeakingPart);
  }

  speakingPhaseTimerEl.textContent = formatTime(state.speakingPhaseSec);
  state.speakingTimerId = setInterval(() => {
    state.speakingPhaseSec -= 1;
    speakingPhaseTimerEl.textContent = formatTime(Math.max(0, state.speakingPhaseSec));
    if (state.speakingPhaseSec <= 0) {
      clearSpeakingTimer();
      onDone();
    }
  }, 1000);
}

async function finishSpeakingPart() {
  clearSpeakingTimer();
  state.speakingPhase = "done";
  speakingPhaseLabelEl.className = "phase-pill done";
  speakingPhaseLabelEl.textContent = "Hoàn thành phần";
  speakingPhaseTimerEl.textContent = "00:00";
  speakingStartBtn.disabled = false;
  await stopRecordingAndWait();
}

async function skipSpeakingPhase() {
  const spec = (state.exam.speaking || {})[state.activeSpeakingPart] || {};
  if (state.speakingPhase === "prep") {
    runSpeakingPhase("speak", Number(spec.speak_sec || 180), finishSpeakingPart);
  } else if (state.speakingPhase === "speak") {
    await finishSpeakingPart();
  } else {
    // Move to next part if idle/done
    const idx = SPEAKING_PARTS.indexOf(state.activeSpeakingPart);
    if (idx < SPEAKING_PARTS.length - 1) {
      renderSpeakingPart(SPEAKING_PARTS[idx + 1]);
    }
  }
}

async function startMicrophoneRecording(partName) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
    recStatusTextEl.textContent =
      "Trình duyệt không hỗ trợ ghi âm trực tiếp hoặc chưa có micro. Hãy dùng nút tải lên tệp ghi âm dự phòng.";
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.mediaStream = stream;
    state.recordedChunks = [];
    state.recordingPart = partName;

    const recorder = new MediaRecorder(stream);
    state.mediaRecorder = recorder;

    recorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) state.recordedChunks.push(ev.data);
    };

    recorder.onstop = () => {
      const mime = recorder.mimeType || "audio/webm";
      let ext = ".webm";
      if (mime.includes("ogg")) ext = ".ogg";
      else if (mime.includes("wav")) ext = ".wav";
      else if (mime.includes("mpeg") || mime.includes("mp3")) ext = ".mp3";

      const blob = new Blob(state.recordedChunks, { type: mime });
      if (blob.size > 0) {
        const targetPart = state.recordingPart || state.activeSpeakingPart;
        const filename = `${targetPart}${ext}`;
        const prev = state.speakingFiles[targetPart];
        if (prev && prev.url) URL.revokeObjectURL(prev.url);
        const url = URL.createObjectURL(blob);
        state.speakingFiles[targetPart] = { file: blob, filename, url };
        if (targetPart === state.activeSpeakingPart) updateSpeakingPreviewUI();
        recStatusTextEl.textContent = `Đã ghi âm xong ${targetPart.toUpperCase()} (${Math.round(blob.size / 1024)} KB).`;
      }
      recDotEl.classList.add("hidden");
      manualRecBtn.textContent = "Ghi âm thủ công";
      if (state.mediaStream) {
        state.mediaStream.getTracks().forEach((t) => t.stop());
        state.mediaStream = null;
      }
    };

    recorder.start();
    recDotEl.classList.remove("hidden");
    recStatusTextEl.textContent = `Đang ghi âm ${partName.toUpperCase()}...`;
    manualRecBtn.textContent = "Dừng ghi âm";
  } catch (err) {
    recDotEl.classList.add("hidden");
    recStatusTextEl.textContent =
      `Không truy cập được micro (${err.message}). Bạn có thể dùng nút tải lên tệp ghi âm dự phòng.`;
  }
}

async function toggleManualRecording() {
  if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
    await stopRecordingAndWait();
  } else {
    await startMicrophoneRecording(state.activeSpeakingPart);
  }
}

// ===== SUBMIT & RESULTS =====
async function submitExam() {
  state.isSubmitting = true;
  clearInterval(state.mainTimerId);
  clearInterval(state.draftIntervalId);
  primaryActionBtn.disabled = true;
  primaryActionBtn.textContent = "Đang nộp bài...";

  if (!listeningAudioEl.paused) {
    listeningAudioEl.pause();
  }

  try {
    const payload = {
      exam_id: state.examId,
      mode: state.mode,
      listening_answers: state.listeningAnswers,
      reading_answers: state.readingAnswers,
      writing_answers: state.writingAnswers,
    };

    const res = await fetch("/api/submissions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error(`Lỗi nộp bài: HTTP ${res.status}`);
    }
    let record = await res.json();
    const submissionId = record.submission_id;

    // Upload speaking audio files if present
    const partsToUpload = SPEAKING_PARTS.filter((p) => state.speakingFiles[p]);
    for (const partName of partsToUpload) {
      const entry = state.speakingFiles[partName];
      const formData = new FormData();
      formData.append("file", entry.file, entry.filename);
      const upRes = await fetch(
        `/api/submissions/${encodeURIComponent(submissionId)}/speaking/${partName}`,
        { method: "POST", body: formData }
      );
      if (!upRes.ok) {
        const errText = await upRes.text();
        console.error(`Lỗi tải lên ${partName}:`, errText);
      }
    }

    if (partsToUpload.length > 0) {
      const freshRes = await fetch(`/api/submissions/${encodeURIComponent(submissionId)}`);
      if (freshRes.ok) record = await freshRes.json();
    }

    clearWritingDrafts();
    renderResults(record);
    window.history.replaceState({}, "", `/exam.html?submission_id=${encodeURIComponent(submissionId)}`);
  } catch (err) {
    alert(`Không thể nộp bài: ${err.message}`);
    state.isSubmitting = false;
    primaryActionBtn.disabled = false;
    primaryActionBtn.textContent = "Nộp bài";
  }
}

function renderObjectiveReview(container, title, sectionData) {
  container.classList.remove("hidden");
  container.innerHTML = "";
  const h3 = document.createElement("h3");
  h3.textContent = `${title} — ${sectionData.correct}/${sectionData.total} câu đúng (${sectionData.score_10}/10)`;
  container.appendChild(h3);

  const wrap = document.createElement("div");
  wrap.className = "review-table-wrap";
  const table = document.createElement("table");
  table.className = "review-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>Câu</th>
        <th>Nội dung</th>
        <th>Bạn chọn</th>
        <th>Đáp án chuẩn</th>
        <th>Giải thích (Explanation)</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const tbody = table.querySelector("tbody");

  (sectionData.details || []).forEach((item) => {
    const tr = document.createElement("tr");
    tr.className = item.is_correct ? "row-correct" : "row-wrong";

    const tdId = document.createElement("td");
    tdId.innerHTML = `<strong>${item.id}</strong>`;

    const tdQ = document.createElement("td");
    tdQ.textContent = item.question;

    const tdSel = document.createElement("td");
    tdSel.textContent = item.selected_answer || "Chưa chọn";

    const tdAns = document.createElement("td");
    tdAns.innerHTML = `<strong>${item.correct_answer}</strong>`;

    const tdExp = document.createElement("td");
    tdExp.textContent = item.explanation || "";

    tr.append(tdId, tdQ, tdSel, tdAns, tdExp);
    tbody.appendChild(tr);
  });

  wrap.appendChild(table);
  container.appendChild(wrap);
}

function stopGradingPolling() {
  clearInterval(state.pollIntervalId);
  clearInterval(state.pollWaitTimerId);
  state.pollIntervalId = null;
  state.pollWaitTimerId = null;
}

async function refreshAuthInfo() {
  try {
    const res = await fetch("/api/auth/me");
    if (res.ok) {
      state.authInfo = await res.json();
    }
  } catch {
    // ignore transient error
  }
}

function startGradingPolling(submissionId) {
  if (state.pollIntervalId) return;
  state.pollElapsedSec = 0;

  state.pollWaitTimerId = setInterval(() => {
    state.pollElapsedSec += 1;
    document.querySelectorAll(".grading-elapsed").forEach((el) => {
      el.textContent = `Đã chờ ${state.pollElapsedSec}s`;
    });
  }, 1000);

  state.pollIntervalId = setInterval(async () => {
    try {
      const res = await fetch(`/api/submissions/${encodeURIComponent(submissionId)}`);
      if (!res.ok) return;
      const fresh = await res.json();
      const wStatus = (fresh.writing || {}).status;
      const sStatus = (fresh.speaking || {}).status;
      const finished = !["queued", "grading"].includes(wStatus) && !["queued", "grading"].includes(sStatus);
      if (finished) {
        await refreshAuthInfo();
        stopGradingPolling();
      }
      renderResults(fresh);
    } catch {
      // keep polling on transient error
    }
  }, 2500);
}

function appendQuotaControls(actionGroup, container, skill, currentStatus, btn) {
  const showQuota = state.authInfo && state.authInfo.group_mode && !state.authInfo.is_admin;
  if (!showQuota) return;

  const rem = Number((state.authInfo.remaining_quota || {})[skill] ?? 0);
  const lim = Number((state.authInfo.daily_limits || {})[skill] ?? (skill === "writing" ? 8 : 10));

  const badge = document.createElement("span");
  badge.className = "quota-hint-badge";
  if (rem <= 0) badge.classList.add("empty");
  else if (rem <= 2) badge.classList.add("warn");
  badge.textContent = `còn ${rem}/${lim} lượt hôm nay`;
  actionGroup.appendChild(badge);

  if (rem <= 0) {
    btn.disabled = true;
    btn.title = "Bạn đã dùng hết lượt chấm AI hôm nay.";
    const box = document.createElement("div");
    box.className = "quota-exhausted-box";
    box.textContent =
      state.quotaMessages[skill] ||
      `Bạn đã dùng hết ${lim}/${lim} lượt chấm AI ${skill === "writing" ? "Writing" : "Speaking"} hôm nay. ` +
        "Hạn mức sẽ tự động đặt lại vào 00:00 ngày mai (giờ máy lab). " +
        "Bài đã làm vẫn được lưu nguyên, phần Nghe/Đọc vẫn dùng bình thường. Liên hệ quản trị viên nếu cần thêm lượt.";
    container.appendChild(box);
  }
}

async function triggerAIGrading(skill, currentStatus = "") {
  const subId = state.activeSubmissionId;
  if (!subId) return;

  const showQuota = state.authInfo && state.authInfo.group_mode && !state.authInfo.is_admin;
  if (showQuota && currentStatus === "completed") {
    const rem = Number((state.authInfo.remaining_quota || {})[skill] ?? 0);
    const ok = window.confirm(
      `Bài này đã có kết quả chấm AI. Chấm lại sẽ trừ 1 lượt hôm nay (hiện còn ${rem} lượt). Bạn có muốn tiếp tục?`
    );
    if (!ok) return;
  }

  const endpoint =
    skill === "writing"
      ? `/api/submissions/${encodeURIComponent(subId)}/grade-writing`
      : `/api/submissions/${encodeURIComponent(subId)}/grade-speaking`;

  try {
    const res = await fetch(endpoint, { method: "POST" });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errJson = await res.json();
        detail = errJson.detail || detail;
      } catch {
        // ignore
      }
      if (res.status === 429 && detail.includes("00:00")) {
        state.quotaMessages[skill] = detail;
        await refreshAuthInfo();
        if (state.lastRecord) renderResults(state.lastRecord);
        return;
      }
      alert(`Không thể bắt đầu chấm AI (${skill}): ${detail}`);
      return;
    }

    state.quotaMessages[skill] = "";
    await refreshAuthInfo();
    const freshRes = await fetch(`/api/submissions/${encodeURIComponent(subId)}`);
    if (freshRes.ok) {
      const fresh = await freshRes.json();
      renderResults(fresh);
    }
    startGradingPolling(subId);
  } catch (err) {
    alert(`Lỗi gọi API chấm AI: ${err.message}`);
  }
}

function buildErrorsTable(errors) {
  if (!Array.isArray(errors) || errors.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.style.margin = "6px 0 0";
    p.textContent = "Không ghi nhận lỗi nổi bật.";
    return p;
  }
  const wrap = document.createElement("div");
  wrap.className = "review-table-wrap";
  const table = document.createElement("table");
  table.className = "review-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>Câu / Cụm gốc</th>
        <th>Đề xuất sửa</th>
        <th>Lý do (Tiếng Việt)</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const tbody = table.querySelector("tbody");
  errors.forEach((err) => {
    const tr = document.createElement("tr");
    const td1 = document.createElement("td");
    td1.textContent = err.original || "";
    const td2 = document.createElement("td");
    td2.innerHTML = "<strong></strong>";
    td2.querySelector("strong").textContent = err.correction || "";
    const td3 = document.createElement("td");
    td3.textContent = err.reason_vi || "";
    tr.append(td1, td2, td3);
    tbody.appendChild(tr);
  });
  wrap.appendChild(table);
  return wrap;
}

function buildWritingFeedbackCard(title, fb) {
  const card = document.createElement("div");
  card.className = "ai-feedback-card";

  const h4 = document.createElement("h4");
  h4.textContent = `${title} — Điểm AI: ${fb.overall_score ?? 0}/10`;
  card.appendChild(h4);

  const cs = fb.criteria_scores || {};
  const labels = {
    task_fulfilment: "Task Fulfilment",
    organization: "Organization",
    vocabulary: "Vocabulary",
    grammar: "Grammar",
  };
  const grid = document.createElement("div");
  grid.className = "criteria-grid";
  Object.entries(labels).forEach(([k, label]) => {
    const item = document.createElement("div");
    item.className = "criteria-item";
    item.innerHTML = `<div class="criteria-label">${label}</div><div class="criteria-score">${cs[k] ?? 0}/10</div>`;
    grid.appendChild(item);
  });
  card.appendChild(grid);

  const errTitle = document.createElement("strong");
  errTitle.textContent = "Các lỗi nổi bật:";
  card.appendChild(errTitle);
  card.appendChild(buildErrorsTable(fb.errors));

  if (Array.isArray(fb.improvement_tips) && fb.improvement_tips.length > 0) {
    const tipTitle = document.createElement("div");
    tipTitle.style.marginTop = "10px";
    tipTitle.innerHTML = "<strong>Gợi ý cải thiện:</strong>";
    const ul = document.createElement("ul");
    ul.className = "tips-list";
    fb.improvement_tips.forEach((tip) => {
      const li = document.createElement("li");
      li.textContent = tip;
      ul.appendChild(li);
    });
    card.append(tipTitle, ul);
  }
  return card;
}

function statusChipInfo(status, queuePos, estWaitSec) {
  if (status === "queued") {
    const posText = queuePos && queuePos >= 1 ? `vị trí số ${queuePos}` : "đang chờ";
    const etaText =
      estWaitSec !== null && estWaitSec !== undefined && estWaitSec > 0
        ? `, ước tính ~${estWaitSec}s`
        : "";
    return { cls: "status-chip grading", text: `Đang xếp hàng chờ chấm (${posText}${etaText})...` };
  }
  if (status === "grading") return { cls: "status-chip grading", text: "Đang chấm chạy nền... (Chạy 4 luồng CPU, có thể mất vài phút)" };
  if (status === "completed") return { cls: "status-chip completed", text: "Đã hoàn thành chấm AI" };
  if (status === "error") return { cls: "status-chip error", text: "Lỗi chấm AI" };
  return { cls: "status-chip", text: "Chưa chấm AI" };
}

function renderResults(record) {
  clearInterval(state.mainTimerId);
  clearInterval(state.draftIntervalId);
  clearSpeakingTimer();

  state.activeSubmissionId = record.submission_id;
  state.lastRecord = record;

  timerBoxEl.classList.add("hidden");
  primaryActionBtn.classList.add("hidden");
  skillStepsEl.innerHTML = "";
  examTitleEl.textContent = record.exam_title || record.exam_id;
  skillBadgeEl.textContent = "Kết quả bài nộp";

  showSection("results");

  document.getElementById("results-meta").textContent =
    `Mã bài nộp: ${record.submission_id} • Chế độ: ${record.mode} • Thời gian: ${(record.submitted_at || "").replace("T", " ")}`;

  const scoreCards = document.getElementById("score-cards");
  scoreCards.innerHTML = "";

  const l = record.listening || {};
  const r = record.reading || {};
  const w = record.writing || {};
  const s = record.speaking || {};
  const wFb = w.ai_feedback || null;
  const sFb = s.ai_feedback || null;

  const writingBig =
    w.status === "completed" && wFb
      ? `${wFb.overall_score}/10`
      : w.status === "queued"
      ? "Chờ lượt"
      : w.status === "grading"
      ? "Đang chấm"
      : w.status === "error"
      ? "Lỗi AI"
      : w.status === "pending_ai_grading"
      ? "Chưa chấm"
      : "—";

  const speakingBig =
    s.status === "completed" && sFb
      ? `${sFb.overall_score}/10`
      : s.status === "queued"
      ? "Chờ lượt"
      : s.status === "grading"
      ? "Đang chấm"
      : s.status === "error"
      ? "Lỗi AI"
      : s.status === "pending_ai_grading"
      ? "Chưa chấm"
      : "—";

  const cards = [
    {
      title: "Nghe (Listening)",
      big: l.included ? `${l.score_10}/10` : "—",
      sub: l.included ? `Đúng ${l.correct}/${l.total} câu` : "Không nằm trong lượt thi này",
    },
    {
      title: "Đọc (Reading)",
      big: r.included ? `${r.score_10}/10` : "—",
      sub: r.included ? `Đúng ${r.correct}/${r.total} câu` : "Không nằm trong lượt thi này",
    },
    {
      title: "Viết (Writing)",
      big: writingBig,
      sub: `Task 1: ${(w.task1 || {}).word_count || 0} từ • Task 2: ${(w.task2 || {}).word_count || 0} từ`,
    },
    {
      title: "Nói (Speaking)",
      big: speakingBig,
      sub: `${Object.values(s.audio_files || {}).filter(Boolean).length}/3 tệp ghi âm đã nộp`,
    },
  ];

  cards.forEach((c) => {
    const div = document.createElement("div");
    div.className = "score-card";
    div.innerHTML = `<h3>${c.title}</h3><div class="score-big">${c.big}</div><div class="score-sub">${c.sub}</div>`;
    scoreCards.appendChild(div);
  });

  const revL = document.getElementById("review-listening");
  const revR = document.getElementById("review-reading");
  const revW = document.getElementById("review-writing");
  const revS = document.getElementById("review-speaking");

  revL.classList.add("hidden");
  revR.classList.add("hidden");
  revW.classList.add("hidden");
  revS.classList.add("hidden");

  if (l.included) renderObjectiveReview(revL, "Rà soát Nghe (Listening)", l);
  if (r.included) renderObjectiveReview(revR, "Rà soát Đọc (Reading)", r);

  // ===== WRITING =====
  if (w.included || w.status !== "not_attempted") {
    revW.classList.remove("hidden");
    revW.innerHTML = "";

    const headerRow = document.createElement("div");
    headerRow.className = "review-header-row";
    const h3 = document.createElement("h3");
    h3.textContent = "Bài làm Viết (Writing)";

    const actionGroup = document.createElement("div");
    actionGroup.className = "ai-action-group";
    const chipInfo = statusChipInfo(w.status, w.queue_position, w.estimated_wait_sec);
    const chip = document.createElement("span");
    chip.className = chipInfo.cls;
    chip.textContent = chipInfo.text;
    actionGroup.appendChild(chip);

    if (w.status === "queued" || w.status === "grading") {
      const waitSpan = document.createElement("span");
      waitSpan.className = "muted grading-elapsed";
      waitSpan.textContent = `Đã chờ ${state.pollElapsedSec}s`;
      actionGroup.appendChild(waitSpan);
    }

    const gradeWBtn = document.createElement("button");
    gradeWBtn.type = "button";
    gradeWBtn.className = "btn btn-primary";
    gradeWBtn.disabled = w.status === "queued" || w.status === "grading";
    gradeWBtn.textContent =
      w.status === "completed" || w.status === "error"
        ? "Chấm lại"
        : w.status === "queued"
        ? "Đang chờ..."
        : w.status === "grading"
        ? "Đang chấm..."
        : "Chấm bài Viết bằng AI";
    gradeWBtn.addEventListener("click", () => triggerAIGrading("writing", w.status));
    actionGroup.appendChild(gradeWBtn);

    headerRow.append(h3, actionGroup);
    revW.appendChild(headerRow);
    appendQuotaControls(actionGroup, revW, "writing", w.status, gradeWBtn);

    if (w.grading_duration_sec !== null && w.grading_duration_sec !== undefined && w.status !== "grading") {
      const durP = document.createElement("p");
      durP.className = "muted";
      durP.style.margin = "0 0 8px";
      durP.textContent = `Thời gian xử lý AI: ${w.grading_duration_sec} giây`;
      revW.appendChild(durP);
    }

    if (w.status === "error" && w.error_message) {
      const errBox = document.createElement("div");
      errBox.className = "ai-error-box";
      errBox.textContent = `Lỗi chấm bài Viết: ${w.error_message}`;
      revW.appendChild(errBox);
    }

    ["task1", "task2"].forEach((tk, idx) => {
      const t = w[tk] || {};
      const box = document.createElement("div");
      box.className = "essay-review-box";
      const header = document.createElement("strong");
      header.textContent = `Task ${idx + 1} (${t.word_count || 0} / tối thiểu ${t.min_words || 0} từ)`;
      const pre = document.createElement("pre");
      pre.textContent = t.text || "(Để trống)";
      box.append(header, pre);
      revW.appendChild(box);
    });

    if (wFb) {
      const overallNote = document.createElement("p");
      overallNote.innerHTML = `<strong>Điểm tổng Writing (trọng số 1/3 Task 1 + 2/3 Task 2): ${wFb.overall_score}/10</strong>`;
      revW.appendChild(overallNote);
      if (wFb.task1) revW.appendChild(buildWritingFeedbackCard("Nhận xét AI — Task 1", wFb.task1));
      if (wFb.task2) revW.appendChild(buildWritingFeedbackCard("Nhận xét AI — Task 2", wFb.task2));
    }
  }

  // ===== SPEAKING =====
  const audioFiles = s.audio_files || {};
  const hasAnyAudio = Object.values(audioFiles).some(Boolean);
  if (s.included || hasAnyAudio || s.status !== "not_attempted") {
    revS.classList.remove("hidden");
    revS.innerHTML = "";

    const headerRow = document.createElement("div");
    headerRow.className = "review-header-row";
    const h3 = document.createElement("h3");
    h3.textContent = "Bài ghi âm Nói (Speaking)";

    const actionGroup = document.createElement("div");
    actionGroup.className = "ai-action-group";
    const chipInfo = statusChipInfo(s.status, s.queue_position, s.estimated_wait_sec);
    const chip = document.createElement("span");
    chip.className = chipInfo.cls;
    chip.textContent = chipInfo.text;
    actionGroup.appendChild(chip);

    if (s.status === "queued" || s.status === "grading") {
      const waitSpan = document.createElement("span");
      waitSpan.className = "muted grading-elapsed";
      waitSpan.textContent = `Đã chờ ${state.pollElapsedSec}s`;
      actionGroup.appendChild(waitSpan);
    }

    const gradeSBtn = document.createElement("button");
    gradeSBtn.type = "button";
    gradeSBtn.className = "btn btn-primary";
    gradeSBtn.disabled = s.status === "queued" || s.status === "grading" || !hasAnyAudio;
    gradeSBtn.textContent =
      s.status === "completed" || s.status === "error"
        ? "Chấm lại"
        : s.status === "queued"
        ? "Đang chờ..."
        : s.status === "grading"
        ? "Đang xử lý..."
        : "Chấm bài Nói bằng AI";
    if (!hasAnyAudio) {
      gradeSBtn.title = "Cần ít nhất 1 tệp ghi âm Speaking để chấm.";
    }
    gradeSBtn.addEventListener("click", () => triggerAIGrading("speaking", s.status));
    actionGroup.appendChild(gradeSBtn);

    headerRow.append(h3, actionGroup);
    revS.appendChild(headerRow);
    appendQuotaControls(actionGroup, revS, "speaking", s.status, gradeSBtn);

    if (s.grading_duration_sec !== null && s.grading_duration_sec !== undefined && s.status !== "grading") {
      const durP = document.createElement("p");
      durP.className = "muted";
      durP.style.margin = "0 0 8px";
      durP.textContent = `Thời gian xử lý STT + AI: ${s.grading_duration_sec} giây`;
      revS.appendChild(durP);
    }

    if (s.status === "error" && s.error_message) {
      const errBox = document.createElement("div");
      errBox.className = "ai-error-box";
      errBox.textContent = `Lỗi chấm bài Nói: ${s.error_message}`;
      revS.appendChild(errBox);
    }

    const transcripts = s.transcripts || {};
    const speechMetrics = s.speech_metrics || {};

    SPEAKING_PARTS.forEach((p) => {
      const fname = audioFiles[p];
      const box = document.createElement("div");
      box.className = "speaking-review-item";
      const label = document.createElement("div");
      label.innerHTML = `<strong>${p.toUpperCase()}</strong>`;
      box.appendChild(label);

      if (fname) {
        const audio = document.createElement("audio");
        audio.controls = true;
        audio.src = `/api/submissions/${encodeURIComponent(record.submission_id)}/audio/${encodeURIComponent(fname)}`;
        audio.style.width = "100%";
        audio.style.maxWidth = "480px";
        audio.style.marginTop = "6px";
        box.appendChild(audio);
      } else {
        const empty = document.createElement("p");
        empty.className = "muted";
        empty.style.margin = "4px 0 0";
        empty.textContent = "Chưa có tệp ghi âm cho phần này.";
        box.appendChild(empty);
      }

      const metrics = speechMetrics[p];
      if (metrics) {
        const mg = document.createElement("div");
        mg.className = "metrics-grid";
        const mItems = [
          ["Tốc độ nói (WPM)", `${metrics.wpm ?? 0}`],
          ["Số lần ngập ngừng (>0.8s)", `${metrics.long_pause_count ?? 0}`],
          ["Tổng ngập ngừng", `${metrics.total_long_pause_sec ?? 0}s`],
          ["Khoảng lặng dài nhất", `${metrics.max_pause_sec ?? 0}s`],
          ["Tỷ lệ khoảng lặng", `${((metrics.pause_ratio ?? 0) * 100).toFixed(1)}%`],
          ["Tổng số từ", `${metrics.word_count ?? 0}`],
        ];
        mItems.forEach(([ml, mv]) => {
          const mb = document.createElement("div");
          mb.className = "metric-box";
          mb.innerHTML = `<div class="metric-label">${ml}</div><div class="metric-val">${mv}</div>`;
          mg.appendChild(mb);
        });
        box.appendChild(mg);

        const trBox = document.createElement("div");
        trBox.className = "transcript-box";
        trBox.innerHTML = "<strong>Bản chép lời (transcript):</strong> ";
        trBox.appendChild(
          document.createTextNode(
            transcripts[p] ? transcripts[p] : "(Không phát hiện lời nói tiếng Anh rõ ràng)"
          )
        );
        box.appendChild(trBox);

        const lowWords = metrics.low_confidence_words || [];
        if (lowWords.length > 0) {
          const lc = document.createElement("div");
          lc.className = "low-conf-wrap";
          lc.innerHTML =
            "<strong>Từ có xác suất nhận diện thấp</strong> " +
            "(chỉ báo gián tiếp — có thể do phát âm mờ hoặc nhiễu micro, dùng để nhắc tự kiểm tra):";
          const chips = document.createElement("div");
          chips.className = "low-conf-chips";
          lowWords.forEach((wItem) => {
            const sp = document.createElement("span");
            sp.className = "low-conf-chip";
            sp.textContent = `${wItem.word} (${wItem.prob} @ ${wItem.time_sec}s)`;
            chips.appendChild(sp);
          });
          lc.appendChild(chips);
          box.appendChild(lc);
        }
      }

      revS.appendChild(box);
    });

    if (sFb) {
      const card = document.createElement("div");
      card.className = "ai-feedback-card";
      const h4 = document.createElement("h4");
      h4.textContent = `Đánh giá AI Speaking — Điểm tổng: ${sFb.overall_score ?? 0}/10`;
      card.appendChild(h4);

      const cs = sFb.criteria_scores || {};
      const labels = {
        topic_development: "Topic Development",
        vocabulary: "Vocabulary",
        grammar: "Grammar",
      };
      const grid = document.createElement("div");
      grid.className = "criteria-grid";
      Object.entries(labels).forEach(([k, lbl]) => {
        const item = document.createElement("div");
        item.className = "criteria-item";
        item.innerHTML = `<div class="criteria-label">${lbl}</div><div class="criteria-score">${cs[k] ?? 0}/10</div>`;
        grid.appendChild(item);
      });
      card.appendChild(grid);

      if (sFb.fluency_comment_vi) {
        const fl = document.createElement("p");
        fl.innerHTML = "<strong>Nhận xét độ trôi chảy:</strong> ";
        fl.appendChild(document.createTextNode(sFb.fluency_comment_vi));
        card.appendChild(fl);
      }

      const errTitle = document.createElement("strong");
      errTitle.textContent = "Lỗi diễn đạt / ngữ pháp nổi bật:";
      card.appendChild(errTitle);
      card.appendChild(buildErrorsTable(sFb.errors));

      if (Array.isArray(sFb.improvement_tips) && sFb.improvement_tips.length > 0) {
        const tipTitle = document.createElement("div");
        tipTitle.style.marginTop = "10px";
        tipTitle.innerHTML = "<strong>Gợi ý cải thiện:</strong>";
        const ul = document.createElement("ul");
        ul.className = "tips-list";
        sFb.improvement_tips.forEach((tip) => {
          const li = document.createElement("li");
          li.textContent = tip;
          ul.appendChild(li);
        });
        card.append(tipTitle, ul);
      }

      if (sFb.measurement_note) {
        const noteBox = document.createElement("div");
        noteBox.className = "measurement-note-box";
        noteBox.textContent = `Ghi chú đo lường: ${sFb.measurement_note}`;
        card.appendChild(noteBox);
      }

      revS.appendChild(card);
    }
  }

  // Resume polling automatically if page was reloaded while a job is still queued/running
  if (["queued", "grading"].includes(w.status) || ["queued", "grading"].includes(s.status)) {
    startGradingPolling(record.submission_id);
  } else {
    stopGradingPolling();
  }
}

// ===== BOOTSTRAP =====
async function init() {
  try {
    const authRes = await fetch("/api/auth/me");
    if (authRes.ok) {
      const me = await authRes.json();
      state.authInfo = me;
      if (me.group_mode && !me.is_admin && me.status !== "approved") {
        showError("Phiên của bạn chưa được quản trị viên duyệt. Vui lòng quay lại trang chủ để nhập thông tin và chờ duyệt.");
        return;
      }
    }
  } catch {
    // proceed
  }

  if (submissionIdParam) {
    try {
      const res = await fetch(`/api/submissions/${encodeURIComponent(submissionIdParam)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const record = await res.json();
      renderResults(record);
    } catch (err) {
      showError(`Không tìm thấy bài nộp '${submissionIdParam}' (${err.message}).`);
    }
    return;
  }

  if (!examIdParam) {
    showError("Thiếu tham số exam_id trên đường dẫn. Vui lòng quay lại trang chủ để chọn đề thi.");
    return;
  }

  try {
    const res = await fetch(`/api/exams/${encodeURIComponent(examIdParam)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.exam = await res.json();
    state.examId = examIdParam;
    examTitleEl.textContent = (state.exam.metadata || {}).title || examIdParam;

    state.skillSequence = state.mode === "full" ? [...ALL_SKILLS] : [state.mode];

    if (state.skillSequence.includes("listening")) setupListening();
    if (state.skillSequence.includes("reading")) setupReading();
    if (state.skillSequence.includes("writing")) setupWriting();
    if (state.skillSequence.includes("speaking")) setupSpeaking();

    activateSkill(0);
  } catch (err) {
    showError(`Không thể tải đề thi '${examIdParam}': ${err.message}`);
  }
}

init();
