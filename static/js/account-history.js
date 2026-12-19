// Ghi chú: xử lý phiên tài khoản, quyền quản trị và lịch sử ở phía trình duyệt.
// PHẦN 6 — Xác thực, quản trị và chọn lịch sử. Backend là nơi quyết định quyền thật.
        const irisLoginForm = document.querySelector('#user-profile form[action="/oauth/login"]') ||
            document.createRange().createContextualFragment("<form action=\"/oauth/login\" method=\"get\" style=\"display:flex;gap:inherit\">\n                    <button type=\"submit\">Đăng nhập</button>\n                    <button type=\"submit\" title=\"Chọn Đăng ký trên trang Shared Auth\">Đăng ký</button>\n                </form>").firstElementChild;
        // Hiện tên, đăng xuất, sao chép ID hoặc nút đăng nhập/đăng ký; ẩn tab admin.
        function renderIrisAccount() {
            const profile = $('user-profile'); profile.replaceChildren(); $('tab-admin').hidden = !currentAccount?.is_admin;
            if (currentUser) { const name = document.createElement('span'); name.textContent = 'Xin chào, ' + currentUser; const out = document.createElement('button'); out.textContent = 'Đăng xuất'; out.onclick = logout; profile.append(name, out); if (currentAccount?.id) { const copy = document.createElement('button'); copy.textContent = 'ID tài khoản'; copy.title = 'Sao chép ID để cấp quyền quản trị'; copy.onclick = async () => { try { await navigator.clipboard.writeText(currentAccount.id); alert('Đã sao chép ID tài khoản.'); } catch { prompt('ID tài khoản của bạn:', currentAccount.id); } }; profile.append(copy); } }
            else { profile.append(irisLoginForm); }
        }
        // Xác minh token đã lưu; phục hồi tài khoản hoặc dọn token hết hạn.
        async function restoreIrisSession() {
            if (guestMode) return;
            const initialToken = token;
            try { const result = await request('/api/auth/me'); if (token !== initialToken) return; currentUser = result.user.name; currentAccount = result.user; renderIrisAccount(); if ($('sec-history').classList.contains('active')) loadLogs(1); }
            catch (error) { if (token !== initialToken) return; if (error.status === 401) { clearIrisSession(); } else { message('history-status', 'Chưa xác minh được phiên đăng nhập: ' + error.message, true); } }
        }
        // Lấy checkbox lịch sử cá nhân đang hiển thị và không bị vô hiệu hóa.
        function visibleHistoryChecks() { return [...document.querySelectorAll('#history-tbody input[type=checkbox]')].filter(c => !c.disabled && !c.closest('tr').hidden && c.closest('tr').style.display !== 'none') }
        // Đồng bộ số dòng chọn và trạng thái checkbox chọn tất cả lịch sử cá nhân.
        function syncHistorySelection() { const checks = visibleHistoryChecks(), n = checks.filter(c => c.checked).length; const all = $('select-all-history'); all.checked = checks.length > 0 && n === checks.length; all.indeterminate = n > 0 && n < checks.length; all.disabled = checks.length === 0; $('history-selection-count').textContent = 'Đã chọn ' + n + ' / ' + checks.length + ' bản ghi trên trang' }
        // Khôi phục đăng nhập; gắn submit, chọn tất cả, Escape và vòng focus trong hộp xác thực.
        window.addEventListener('DOMContentLoaded', () => {
            renderIrisAccount();
            const entry = $('irisGuest');
            if (guestMode) {
                switchTab('predict');
                entry.textContent = 'Khách · Không lưu lịch sử · Thoát';
                entry.onclick = () => location.assign('/');
                for (const id of ['tab-history','sec-history','export-current']) $(id).style.display = 'none';
                $('btn-submit').textContent = 'Dự đoán';
            } else {
                entry.onclick = () => location.assign('/?guest=1');
                restoreIrisSession();
            }
            $('select-all-history').addEventListener('change', e => { const selected = e.target.checked; visibleHistoryChecks().forEach(c => { c.checked = selected; c.dispatchEvent(new Event('change', { bubbles: true })) }); syncHistorySelection() }); $('history-tbody').addEventListener('change', syncHistorySelection); new MutationObserver(syncHistorySelection).observe($('history-tbody'), { childList: true, subtree: true }); syncHistorySelection();
        });
