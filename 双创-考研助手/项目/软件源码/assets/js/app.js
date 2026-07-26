/**
 * 智学伴 · 主应用模块
 * 登录、导航、全局状态管理
 */
(function () {
    'use strict';

    // ===== 全局状态 =====
    var loggedInUser = null;  // 由 async token 验证设置
    var _loginInProgress = false;  // 防止验证和登录竞态

    // ===== DOM 引用 =====
    var LO = document.getElementById('loginOverlay'),
        LU = document.getElementById('loginUsername'),
        LP = document.getElementById('loginPassword');
    var LB = document.getElementById('loginBtn'),
        LE = document.getElementById('loginError'),
        CB = document.getElementById('closeLoginBtn');
    var UG = document.getElementById('userGreeting'),
        UA = document.getElementById('userAvatar'),
        OB = document.getElementById('logoutBtn');
    var NT = document.querySelectorAll('.nav-tab');
    var VIDS = ['homeView', 'errorsView', 'exercisesView', 'dashboardView', 'socialView', 'libraryView'];

    // ===== 验证已保存的 token 是否有效 =====
    var savedToken = sessionStorage.getItem('studymate_token');
    var savedUser = sessionStorage.getItem('studymate_user');
    if (savedToken && savedUser) {
        fetch('http://localhost:8000/api/auth/me?token=' + savedToken)
            .then(function (r) { if (!r.ok) throw new Error('invalid'); return r.json(); })
            .then(function (d) {
                var nm = d.user.nickname || d.user.username;
                sessionStorage.setItem('studymate_nickname', nm);
                updateLoginUI(nm);
                loggedInUser = d.user.username;
            })
            .catch(function () {
                // Token 无效，但不清除 sessionStorage（避免和用户手动登录冲突）
                // 只保持未登录状态，后续用户点击时会重新登录
                loggedInUser = null;
            });
    }

    // ===== 视图切换 =====
    window.showView = function (v) {
        VIDS.forEach(function (id) {
            var el = document.getElementById(id);
            if (el) el.classList.toggle('view-hidden', id !== v + 'View');
        });
        NT.forEach(function (t) { t.classList.toggle('active', t.dataset.tab === v); });
        if (v === 'exercises') setTimeout(renderExamPapers, 50);
        if (v === 'dashboard') setTimeout(initDashboard, 150);
        if (v === 'social') setTimeout(initSocial, 150);
    };

    // ===== 登录/注册逻辑 =====
    var loginView = document.getElementById('loginFormView');
    var registerView = document.getElementById('registerFormView');
    var loginBtn = document.getElementById('loginBtn');
    var registerBtn = document.getElementById('registerBtn');
    var loginFormTitle = document.getElementById('loginFormTitle');
    var loginFormSubtitle = document.getElementById('loginFormSubtitle');
    var loginFormExtra = document.getElementById('loginFormExtra');
    var showRegisterBtn = document.getElementById('showRegisterBtn');
    var backToLoginBtn = document.getElementById('backToLoginBtn');
    var regUsername = document.getElementById('regUsername');
    var regNickname = document.getElementById('regNickname');
    var regPassword = document.getElementById('regPassword');
    var regPassword2 = document.getElementById('regPassword2');
    var registerError = document.getElementById('registerError');
    var showLoginBtn = backToLoginBtn ? backToLoginBtn.querySelector('a') : null;

    function showLogin() { if (LO) LO.style.display = 'flex'; if (LE) LE.classList.add('hidden');
        if (loginView) loginView.classList.remove('hidden');
        if (registerView) registerView.classList.add('hidden');
        if (loginBtn) loginBtn.classList.remove('hidden');
        if (registerBtn) registerBtn.classList.add('hidden');
        if (loginFormTitle) loginFormTitle.textContent = '欢迎登录';
        if (loginFormSubtitle) loginFormSubtitle.textContent = '智学伴 · 你的AI学习搭子';
        if (loginFormExtra) loginFormExtra.classList.remove('hidden');
        if (backToLoginBtn) backToLoginBtn.classList.add('hidden');
        // 清空输入框
        if (LU) LU.value = '';
        if (LP) LP.value = '';
    }
    function hideLogin() { if (LO) LO.style.display = 'none'; }

    /**
     * 更新登录后 UI：显示用户昵称和退出按钮
     */
    function updateLoginUI(displayName) {
        if (UG) UG.textContent = 'Hi, ' + (displayName || '同学');
        if (OB) OB.classList.remove('hidden');
    }

    window.showLogin = showLogin;

    if (UG) UG.addEventListener('click', showLogin);
    if (UA) UA.addEventListener('click', showLogin);
    if (CB) CB.addEventListener('click', hideLogin);
    if (LO) LO.addEventListener('click', function (e) { if (e.target === LO) hideLogin(); });

    // 切换到注册
    if (showRegisterBtn) showRegisterBtn.addEventListener('click', function () {
        if (loginView) loginView.classList.add('hidden');
        if (registerView) registerView.classList.remove('hidden');
        if (loginBtn) loginBtn.classList.add('hidden');
        if (registerBtn) registerBtn.classList.remove('hidden');
        if (loginFormTitle) loginFormTitle.textContent = '注册账号';
        if (loginFormSubtitle) loginFormSubtitle.textContent = '加入智学伴，开启智能学习之旅';
        if (loginFormExtra) loginFormExtra.classList.add('hidden');
        if (backToLoginBtn) backToLoginBtn.classList.remove('hidden');
        if (LE) LE.classList.add('hidden');
    });
    // 返回登录
    if (backToLoginBtn) backToLoginBtn.addEventListener('click', function () {
        showLogin();
    });
    // 点击已有账号返回登录
    if (showLoginBtn) showLoginBtn.addEventListener('click', function () {
        showLogin();
    });

    async function doLogin() {
        var u = LU.value.trim(),
            p = LP.value.trim();
        if (!u || !p) { LE.textContent = '请输入用户名和密码'; LE.classList.remove('hidden'); return; }
        _loginInProgress = true;
        try {
            console.log('[Login] Sending request...');
            var resp = await fetch('http://localhost:8000/api/auth/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username: u, password: p })
            });
            console.log('[Login] Response status:', resp.status, 'ok:', resp.ok);
            if (!resp.ok) {
                var errDetail = '';
                try { var errData = await resp.json(); errDetail = errData.detail || ''; console.log('[Login] Error body:', errData); } catch (e) { console.log('[Login] Parse error body failed:', e); }
                LE.textContent = errDetail || '用户名或密码错误（状态码:' + resp.status + '）';
                LE.classList.remove('hidden');
                return;
            }
            var data = await resp.json();
            console.log('[Login] Response data:', data);
            if (!data || !data.user || !data.token) {
                console.error('[Login] Invalid response format:', data);
                LE.textContent = '登录返回格式异常，请检查后端'; LE.classList.remove('hidden'); _loginInProgress = false; return;
            }
            var displayName = data.user.nickname || data.user.username;
            console.log('[Login] Login success, user:', displayName, 'token:', data.token.substring(0, 10) + '...');
            sessionStorage.setItem('studymate_user', data.user.username);
            sessionStorage.setItem('studymate_token', data.token);
            sessionStorage.setItem('studymate_nickname', displayName);
            loggedInUser = data.user.username;
            updateLoginUI(displayName);
            hideLogin();
            _loginInProgress = false;
        } catch (e) {
            console.error('[Login] Exception:', e);
            LE.textContent = '登录失败，请确保后端服务已启动'; LE.classList.remove('hidden');
            _loginInProgress = false;
        }
    }

    async function doRegister() {
        var u = regUsername.value.trim(),
            n = regNickname.value.trim(),
            p = regPassword.value.trim(),
            p2 = regPassword2.value.trim();
        if (!u || u.length < 2) { registerError.textContent = '用户名至少2个字符'; registerError.classList.remove('hidden'); return; }
        if (!p || p.length < 4) { registerError.textContent = '密码至少4个字符'; registerError.classList.remove('hidden'); return; }
        if (p !== p2) { registerError.textContent = '两次密码不一致'; registerError.classList.remove('hidden'); return; }
        _loginInProgress = true;
        try {
            var resp = await fetch('http://localhost:8000/api/auth/register', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username: u, password: p, nickname: n })
            });
            if (!resp.ok) {
                var errData2 = await resp.json();
                registerError.textContent = errData2.detail || '注册失败（状态码:' + resp.status + '）'; registerError.classList.remove('hidden'); _loginInProgress = false; return;
            }
            var data = await resp.json();
            console.log('[Register] Success:', data);
            var displayName = n || u;
            sessionStorage.setItem('studymate_user', data.user.username);
            sessionStorage.setItem('studymate_token', data.token);
            sessionStorage.setItem('studymate_nickname', displayName);
            loggedInUser = data.user.username;
            updateLoginUI(displayName);
            hideLogin();
            _loginInProgress = false;
        } catch (e) {
            console.error('[Register] Exception:', e);
            registerError.textContent = '注册失败，请确保后端服务已启动'; registerError.classList.remove('hidden');
            _loginInProgress = false;
        }
    }

    if (loginBtn) loginBtn.addEventListener('click', doLogin);
    if (registerBtn) registerBtn.addEventListener('click', doRegister);
    [LU, LP].forEach(function (el) {
        if (el) el.addEventListener('keydown', function (e) { if (e.key === 'Enter') doLogin(); });
    });
    [regUsername, regNickname, regPassword, regPassword2].forEach(function (el) {
        if (el) el.addEventListener('keydown', function (e) { if (e.key === 'Enter') doRegister(); });
    });

    if (OB) OB.addEventListener('click', function () {
        sessionStorage.removeItem('studymate_user');
        sessionStorage.removeItem('studymate_token');
        sessionStorage.removeItem('studymate_nickname');
        loggedInUser = null;
        if (UG) UG.textContent = 'Hi, 同学';
        if (UA) UA.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" class="w-5 h-5"><path fill-rule="evenodd" d="M7.5 6a4.5 4.5 0 119 0 4.5 4.5 0 01-9 0zM3.751 20.105a8.25 8.25 0 0116.498 0 .75.75 0 01-.437.695A18.683 18.683 0 0112 22.5c-2.786 0-5.433-.608-7.812-1.7a.75.75 0 01-.437-.695z" clip-rule="evenodd"/></svg>';
        if (OB) OB.classList.add('hidden');
    });
    if (loggedInUser) updateLoginUI(loggedInUser);

    // ===== 导航绑定 =====
    NT.forEach(function (t) {
        t.addEventListener('click', function () {
            if (!loggedInUser && t.dataset.tab !== 'home') { showLogin(); return; }
            window.showView(t.dataset.tab);
        });
    });
    document.querySelectorAll('[data-quicknav]').forEach(function (el) {
        el.addEventListener('click', function () {
            if (!loggedInUser) { showLogin(); return; }
            window.showView(el.dataset.quicknav);
        });
    });

    window.clearResult = function () {
        var rs = document.getElementById('resultSection'),
            rc = document.getElementById('resultContent');
        if (rs) rs.classList.add('hidden');
        if (rc) rc.innerHTML = '';
    };

    // ===== 文件上传 =====
    var UT = document.getElementById('uploadTrigger'),
        FI = document.getElementById('fileUpload');
    if (UT && FI) {
        UT.addEventListener('click', function () { FI.click(); });
        FI.addEventListener('change', function (e) {
            var f = e.target.files[0];
            if (!f) return;
            var fd = new FormData();
            fd.append('file', f);
            fetch('http://localhost:8000/upload', { method: 'POST', body: fd })
                .then(function (r) { if (!r.ok) throw Error(); return r.json(); })
                .then(function (d) {
                    document.getElementById('uploadedFilePreview').classList.remove('hidden');
                    document.getElementById('previewFileName').textContent = f.name;
                    document.getElementById('previewFileSize').textContent = (f.size / 1024 / 1024).toFixed(1) + 'MB';
                    document.getElementById('previewStatus').textContent = '上传成功';
                    // 保存文件 ID 到 sessionStorage，供划重点/出考题/思维导图使用
                    sessionStorage.setItem('lastFileId', d.file_id);
                })
                .catch(function () { alert('上传需要后端服务，请启动 backend'); });
        });
        // 拖拽上传
        UT.addEventListener('dragover', function (e) { e.preventDefault(); UT.classList.add('border-indigo-500', 'bg-indigo-50/30'); });
        UT.addEventListener('dragleave', function (e) { e.preventDefault(); UT.classList.remove('border-indigo-500', 'bg-indigo-50/30'); });
        UT.addEventListener('drop', function (e) {
            e.preventDefault();
            UT.classList.remove('border-indigo-500', 'bg-indigo-50/30');
            if (FI && e.dataTransfer.files[0]) { FI.files = e.dataTransfer.files; FI.dispatchEvent(new Event('change')); }
        });
    }

    // ===== 首页快速操作 =====
    document.querySelectorAll('[data-action]').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var action = this.dataset.action;
            var fid = sessionStorage.getItem('lastFileId');
            if (!fid) { alert('请先上传文件'); return; }
            var endpoints = { summary: 'summary', exam: 'exam', mindmap: 'mindmap' };
            if (!endpoints[action]) return;
            document.getElementById('resultSection').classList.remove('hidden');
            document.getElementById('resultTitle').textContent = { summary: '⭐ 文档摘要', exam: '📝 模拟试题', mindmap: '🔗 思维导图' } [action];
            document.getElementById('resultStatus').textContent = 'AI 生成中...';
            document.getElementById('resultContent').innerHTML = '<div class="analyzing-pulse text-indigo-600">🤖 AI 正在分析...</div>';
            fetch('http://localhost:8000/' + endpoints[action] + '/' + fid)
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    var md = d.result || '生成失败';
                    document.getElementById('resultStatus').textContent = '✅ 完成';
                    if (window.marked) {
                        document.getElementById('resultContent').innerHTML = window.marked.parse(md);
                    } else {
                        document.getElementById('resultContent').innerHTML = '<pre class="whitespace-pre-wrap">' + md + '</pre>';
                    }
                    // 渲染 Mermaid
                    if (action === 'mindmap') {
                        setTimeout(function () {
                            document.querySelectorAll('#resultContent .mermaid').forEach(function (el) {
                                try { window.mermaid && window.mermaid.run({ nodes: [el] }); } catch (e) { }
                            });
                        }, 300);
                    }
                })
                .catch(function () {
                    document.getElementById('resultStatus').textContent = '❌ 失败';
                    document.getElementById('resultContent').innerHTML = '<p class="text-red-500">⚠️ 请确保后端服务已启动</p>';
                });
        });
    });

    // ===== 刷新按钮 =====
    var refreshBtns = {
        refreshSocial: 'initSocial',
        refreshDashboard: 'initDashboard',
        refreshHistoryBtn: 'loadExamHistory'
    };
    Object.keys(refreshBtns).forEach(function (id) {
        var btn = document.getElementById(id);
        if (btn) btn.addEventListener('click', function () {
            var fnName = refreshBtns[id];
            if (window[fnName]) window[fnName]();
        });
    });

    // 历史详情关闭
    var closeBtn = document.getElementById('closeHistoryDetail');
    if (closeBtn) closeBtn.addEventListener('click', function () {
        document.getElementById('historyDetailModal').classList.add('hidden');
    });
    var modal = document.getElementById('historyDetailModal');
    if (modal) modal.addEventListener('click', function (e) {
        if (e.target === this) this.classList.add('hidden');
    });

    // ===== 启动 =====
    window.showView('home');
    console.log('✅ 智学伴 App 已加载');
})();
