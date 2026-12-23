const loginSection = document.getElementById("admin-login-section");
const loginForm = document.getElementById("admin-login-form");
const loginError = document.getElementById("admin-login-error");
const loginBtn = document.getElementById("admin-login-btn");
const logoutBtn = document.getElementById("admin-logout-btn");
const dashboard = document.getElementById("admin-dashboard");

const statActive = document.getElementById("stat-active");
const statQueue = document.getElementById("stat-queue");
const statQueueDetail = document.getElementById("stat-queue-detail");
const statStorage = document.getElementById("stat-storage");
const statStorageSub = document.getElementById("stat-storage-sub");

const pendingCount = document.getElementById("pending-count");
const pendingList = document.getElementById("pending-list");
const approvedCount = document.getElementById("approved-count");
const approvedList = document.getElementById("approved-list");
const inactiveCount = document.getElementById("inactive-count");
const inactiveList = document.getElementById("inactive-list");

let refreshTimerId = null;

function stopRefresh() {
  if (refreshTimerId) {
    clearInterval(refreshTimerId);
    refreshTimerId = null;
  }
}

function showLogin(msg = "") {
  stopRefresh();
  dashboard.classList.add("hidden");
  logoutBtn.classList.add("hidden");
  loginSection.classList.remove("hidden");
  if (msg) {
    loginError.textContent = msg;
    loginError.classList.remove("hidden");
  } else {
    loginError.classList.add("hidden");
  }
}

async function sessionAction(sessionId, action) {
  try {
    const res = await fetch(`/api/admin/sessions/${encodeURIComponent(sessionId)}/${action}`, {
      method: "POST",
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      alert(data.detail || `Thao tác thất bại (HTTP ${res.status})`);
      return;
    }
    await fetchAdminData();
  } catch (err) {
    alert(`Lỗi kết nối: ${err.message}`);
  }
}

function renderPending(items) {
  pendingCount.textContent = `${items.length} yêu cầu`;
  if (!items.length) {
    pendingList.innerHTML = '<p class="muted">Không có yêu cầu chờ duyệt.</p>';
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "history-table-wrap";
  const table = document.createElement("table");
  table.className = "history-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>Họ và tên</th>
        <th>MSSV</th>
        <th>Mã đối chiếu</th>
        <th>Thời gian gửi</th>
        <th>Thao tác</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const tbody = table.querySelector("tbody");
  items.forEach((s) => {
    const tr = document.createElement("tr");

    const tdName = document.createElement("td");
    tdName.textContent = s.full_name;

    const tdSid = document.createElement("td");
    tdSid.textContent = s.student_id;
    if (s.duplicate_student_id) {
      const dup = document.createElement("span");
      dup.className = "dup-badge";
      dup.textContent = "TRÙNG MSSV";
      tdSid.appendChild(dup);
    }

    const tdCode = document.createElement("td");
    const chip = document.createElement("span");
    chip.className = "code-chip";
    chip.textContent = s.verification_code;
    tdCode.appendChild(chip);

    const tdTime = document.createElement("td");
    tdTime.textContent = (s.created_at || "").replace("T", " ");

    const tdAct = document.createElement("td");
    const grp = document.createElement("div");
    grp.className = "action-btns";

    const approveBtn = document.createElement("button");
    approveBtn.type = "button";
    approveBtn.className = "btn btn-success btn-sm";
    approveBtn.textContent = "Duyệt";
    approveBtn.addEventListener("click", () => sessionAction(s.session_id, "approve"));

    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "btn btn-danger btn-sm";
    rejectBtn.textContent = "Từ chối";
    rejectBtn.addEventListener("click", () => sessionAction(s.session_id, "reject"));

    grp.append(approveBtn, rejectBtn);
    tdAct.appendChild(grp);

    tr.append(tdName, tdSid, tdCode, tdTime, tdAct);
    tbody.appendChild(tr);
  });
  wrap.appendChild(table);
  pendingList.innerHTML = "";
  pendingList.appendChild(wrap);
}

function renderApproved(items, wQuota, sQuota) {
  approvedCount.textContent = `${items.length} phiên`;
  if (!items.length) {
    approvedList.innerHTML = '<p class="muted">Chưa có học viên nào được duyệt.</p>';
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "history-table-wrap";
  const table = document.createElement("table");
  table.className = "history-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>Họ và tên</th>
        <th>MSSV</th>
        <th>Lượt AI hôm nay</th>
        <th>Hoạt động cuối</th>
        <th>Thao tác</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const tbody = table.querySelector("tbody");
  items.forEach((s) => {
    const tr = document.createElement("tr");

    const tdName = document.createElement("td");
    tdName.textContent = s.full_name;
    if (s.is_active_recently) {
      const ok = document.createElement("span");
      ok.className = "status-pill ok";
      ok.style.marginLeft = "6px";
      ok.textContent = "Online";
      tdName.appendChild(ok);
    }

    const tdSid = document.createElement("td");
    tdSid.textContent = s.student_id;

    const u = s.daily_usage || {};
    const tdUsage = document.createElement("td");
    tdUsage.textContent = `Viết: ${u.writing ?? 0}/${wQuota} • Nói: ${u.speaking ?? 0}/${sQuota}`;

    const tdLast = document.createElement("td");
    tdLast.textContent = (s.last_active_at || "").replace("T", " ");

    const tdAct = document.createElement("td");
    const grp = document.createElement("div");
    grp.className = "action-btns";

    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "btn btn-secondary btn-sm";
    resetBtn.textContent = "Đặt lại lượt hôm nay";
    resetBtn.addEventListener("click", () => {
      if (window.confirm(`Đặt lại lượt chấm AI hôm nay về 0 cho ${s.full_name} (${s.student_id})?`)) {
        sessionAction(s.session_id, "reset-quota");
      }
    });

    const revokeBtn = document.createElement("button");
    revokeBtn.type = "button";
    revokeBtn.className = "btn btn-danger btn-sm";
    revokeBtn.textContent = "Thu hồi quyền (Revoke)";
    revokeBtn.addEventListener("click", () => sessionAction(s.session_id, "revoke"));

    grp.append(resetBtn, revokeBtn);
    tdAct.appendChild(grp);

    tr.append(tdName, tdSid, tdUsage, tdLast, tdAct);
    tbody.appendChild(tr);
  });
  wrap.appendChild(table);
  approvedList.innerHTML = "";
  approvedList.appendChild(wrap);
}

function renderInactive(items) {
  inactiveCount.textContent = `${items.length} phiên`;
  if (!items.length) {
    inactiveList.innerHTML = '<p class="muted">Chưa có phiên nào.</p>';
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "history-table-wrap";
  const table = document.createElement("table");
  table.className = "history-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>Họ và tên</th>
        <th>MSSV</th>
        <th>Trạng thái</th>
        <th>Thời gian tạo</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const tbody = table.querySelector("tbody");
  items.forEach((s) => {
    const tr = document.createElement("tr");
    const statusText = s.status === "revoked" ? "Đã thu hồi" : "Đã từ chối";
    tr.innerHTML = `<td></td><td></td><td><span class="status-pill">${statusText}</span></td><td></td>`;
    tr.children[0].textContent = s.full_name;
    tr.children[1].textContent = s.student_id;
    tr.children[3].textContent = (s.created_at || "").replace("T", " ");
    tbody.appendChild(tr);
  });
  wrap.appendChild(table);
  inactiveList.innerHTML = "";
  inactiveList.appendChild(wrap);
}

async function fetchAdminData() {
  const res = await fetch("/api/admin/sessions");
  if (res.status === 401 || res.status === 403) {
    showLogin();
    return false;
  }
  if (!res.ok) return false;

  const data = await res.json();
  loginSection.classList.add("hidden");
  dashboard.classList.remove("hidden");
  logoutBtn.classList.remove("hidden");

  const limits = data.daily_limits || {};
  const wLimit = limits.writing ?? data.daily_writing_quota ?? 8;
  const sLimit = limits.speaking ?? data.daily_speaking_quota ?? 10;

  statActive.textContent = `${data.active_users_count ?? 0} / ${data.max_active_users ?? 10}`;

  const q = data.ai_queue || {};
  const maxQ = data.max_ai_queue ?? q.max_queue ?? 8;
  statQueue.textContent = `${q.running_count ?? 0} chạy • ${q.waiting_count ?? 0} chờ`;
  statQueueDetail.textContent = q.running
    ? `Đang xử lý: ${q.running} (tối đa ${maxQ} chờ)`
    : `Rảnh (tối đa ${maxQ} chờ)`;

  const st = data.storage || {};
  statStorage.textContent = `${st.used_mb ?? 0} MB`;
  statStorageSub.textContent = `${st.percent_used ?? 0}% của giới hạn ${st.max_gb ?? 5} GB`;

  renderPending(data.pending || []);
  renderApproved(data.approved || [], wLimit, sLimit);
  renderInactive(data.inactive || []);
  return true;
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginBtn.disabled = true;
  loginError.classList.add("hidden");
  try {
    const password = document.getElementById("admin-password").value;
    const res = await fetch("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      loginError.textContent = data.detail || `Đăng nhập thất bại (HTTP ${res.status})`;
      loginError.classList.remove("hidden");
      return;
    }
    document.getElementById("admin-password").value = "";
    const ok = await fetchAdminData();
    if (ok && !refreshTimerId) {
      refreshTimerId = setInterval(fetchAdminData, 5000);
    }
  } catch (err) {
    loginError.textContent = `Lỗi kết nối: ${err.message}`;
    loginError.classList.remove("hidden");
  } finally {
    loginBtn.disabled = false;
  }
});

logoutBtn.addEventListener("click", async () => {
  await fetch("/api/admin/logout", { method: "POST" });
  showLogin();
});

async function bootstrap() {
  const ok = await fetchAdminData();
  if (ok && !refreshTimerId) {
    refreshTimerId = setInterval(fetchAdminData, 5000);
  }
}

bootstrap();
