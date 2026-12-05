const $ = id => document.getElementById(id);
const paging = {users: {page: 1, request: 0}, logs: {page: 1, request: 0}};
let canDelete = false;
let deleting = false;
const rowChecks = [];
let selectAll;
const picked = new Map();
const usersColumns = [["id", "ID Shared Auth"], ["username", "Tài khoản"], ["name", "Họ tên"],
 ["is_admin", "Quản trị"], ["created_at", "Ngày tạo"]];
const logColumns = [["time", "Ngày giờ"], ["user_id", "ID tài khoản / phiên cũ"],
 ["user", "Người thực hiện"], ["model", "Mô hình"], ["measurements", "SL / SW / PL / PW (cm)"],
 ["result", "Kết quả"], ["elapsed_ms", "Xử lý (ms)"]];
const measurementKeys = ["sepal_length", "sepal_width", "petal_length", "petal_width"];

function format(key, value) {
 if (value == null) return "—";
 if (["created_at", "time"].includes(key)) {
  const raw = String(value);
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/.test(raw) ? raw : raw.replace(" ", "T") + "Z";
  const date = new Date(timestamp);
  return Number.isNaN(+date) ? raw : date.toLocaleString("vi-VN", {timeZone: "Asia/Ho_Chi_Minh"});
 }
 if (key === "is_admin") return value ? "Quản trị" : "Người dùng";
 if (typeof value === "boolean") return value ? "Có" : "Không";
 return String(value);
}

async function request(url, options) {
 const csrfCookie = document.cookie.split("; ").find(value => value.startsWith("iris_csrf_token="));
 const csrf = csrfCookie ? decodeURIComponent(csrfCookie.slice("iris_csrf_token=".length)) : "";
 const headers = {...options?.headers};
 if (csrf && ["DELETE", "POST"].includes(options?.method)) headers["X-CSRF-Token"] = csrf;
 const response = await fetch(url, {cache: "no-store", ...options, headers});
 if (response.status === 401) window.location.assign("/oauth/login");
 const data = await response.json();
 if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Không xử lý được yêu cầu.");
 return data;
}

function updateDelete() {
 $("delete-logs").disabled = deleting || !canDelete || !picked.size;
 $("selection-count").textContent = "Đã chọn " + picked.size + " / " + rowChecks.length + " bản ghi trên trang";
 for (const {box} of rowChecks) box.disabled = deleting;
 if (selectAll) {
  selectAll.disabled = deleting || !rowChecks.length;
  selectAll.checked = rowChecks.length > 0 && picked.size === rowChecks.length;
  selectAll.indeterminate = picked.size > 0 && picked.size < rowChecks.length;
 }
}

function render(kind, rows) {
 const table = $(kind + "-table");
 const columns = kind === "users" ? usersColumns : logColumns;
 table.replaceChildren();
 const head = table.createTHead().insertRow();
 for (const label of [...(kind === "logs" && canDelete ? ["Chọn"] : []), ...columns.map(col => col[1])]) {
  const cell = document.createElement("th");
  cell.scope = "col";
  cell.textContent = label;
  head.append(cell);
 }
 if (kind === "logs" && canDelete) {
  selectAll = document.createElement("input");
  selectAll.type = "checkbox";
  selectAll.setAttribute("aria-label", "Chọn tất cả bản ghi trên trang");
  selectAll.onchange = () => {
   picked.clear();
   for (const {box, key, reference} of rowChecks) {
    box.checked = selectAll.checked;
    if (box.checked) picked.set(key, reference);
   }
   updateDelete();
  };
  head.cells[0].replaceChildren(selectAll, " Chọn tất cả");
 }
 const body = table.createTBody();
 for (const item of rows) {
  const row = body.insertRow();
  if (kind === "logs" && canDelete) {
   const reference = {model: item.model, id: item.id};
   const key = JSON.stringify(reference);
   const box = document.createElement("input");
   box.type = "checkbox";
   box.setAttribute("aria-label", "Chọn bản ghi " + item.id);
   box.onchange = () => {
    if (box.checked) picked.set(key, reference);
    else picked.delete(key);
    updateDelete();
   };
   rowChecks.push({box, key, reference});
   row.insertCell().append(box);
  }
  for (const [key] of columns) {
   const cell = row.insertCell();
   cell.textContent = key === "measurements" ? measurementKeys.map(field => item[field] ?? "—").join(" / ") : format(key, item[key]);
   if (kind === "users" && key === "id" && item.id) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Xem lịch sử";
    button.onclick = () => {
     $("logs-form").elements.user_id.value = item.id;
     document.getElementById("predictions").scrollIntoView({block: "start"});
     load("logs", 1);
    };
    cell.append(" ", button);
   }
  }
 }
}

async function load(kind, page) {
 const state = paging[kind];
 const revision = ++state.request;
 if (kind === "logs") {
  picked.clear();
  rowChecks.length = 0;
  selectAll = undefined;
  canDelete = false;
  updateDelete();
 }
 $(kind + "-status").textContent = "Đang tải…";
 $(kind + "-table").replaceChildren();
 $(kind + "-prev").disabled = true;
 $(kind + "-next").disabled = true;
 const params = new URLSearchParams(
  [...new FormData($(kind + "-form"))].filter(([, value]) => value.trim() !== "")
 );
 params.set("page", page);
 try {
  const data = await request("/api/admin/" + kind + "?" + params);
  if (revision !== state.request) return;
  const maxPage = Math.max(1, Math.ceil(data.total / data.size));
  if (page > maxPage) return load(kind, maxPage);
  state.page = page;
  if (kind === "logs") canDelete = true;
  render(kind, data.items);
  if (kind === "users") {
   const admins = data.items.filter(account => account.is_admin === true).length;
   window.dispatchEvent(new CustomEvent("admin:accounts", {
    detail: {total: data.total, admins, members: data.items.length - admins},
   }));
  }
  if (kind === "logs") updateDelete();
  $(kind + "-status").textContent = data.total + " bản ghi" +
   (kind === "logs" && !canDelete ? " · CSDL đang cấp quyền xem." : "");
  $(kind + "-page").textContent = "Trang " + page + "/" + maxPage;
  $(kind + "-prev").disabled = page <= 1;
  $(kind + "-next").disabled = page >= maxPage;
 } catch (error) {
  if (revision === state.request) {
   $(kind + "-status").textContent = error.message;
   $(kind + "-page").textContent = "";
  }
 }
}

for (const kind of Object.keys(paging)) {
 $(kind + "-form").onsubmit = event => { event.preventDefault(); load(kind, 1); };
 $(kind + "-prev").onclick = () => load(kind, paging[kind].page - 1);
 $(kind + "-next").onclick = () => load(kind, paging[kind].page + 1);
 load(kind, 1);
}

$("delete-logs").onclick = async () => {
 if (deleting || !canDelete || !picked.size || !window.confirm("Xóa " + picked.size + " bản ghi đã chọn?")) return;
 const items = [...picked.values()];
 deleting = true;
 updateDelete();
 try {
  const data = await request("/api/admin/logs", {
   method: "DELETE", headers: {"Content-Type": "application/json"},
   body: JSON.stringify({items, confirm: true})
  });
  $("delete-status").textContent = "Đã xóa " + data.deleted + " bản ghi.";
  await load("logs", paging.logs.page);
 } catch (error) {
  $("delete-status").textContent = error.message;
 } finally {
  deleting = false;
  updateDelete();
 }
};


$("admin-logout").onclick = async event => {
 const button = event.currentTarget;
 button.disabled = true;
 try {
  await request("/api/auth/logout", {method: "POST"});
  window.location.assign("/oauth/logout");
 } catch (error) {
  $("users-status").textContent = error.message;
  button.disabled = false;
 }
};
