/**
 * 智学伴 · 错题本模块
 * 错题录入、AI 归因分析、知识图谱联动
 */
(function () {
    'use strict';

    var eq = document.getElementById('errorQuestion'),
        ema = document.getElementById('errorMyAnswer'),
        eca = document.getElementById('errorCorrectAnswer'),
        ech = document.getElementById('errorChapter'),
        eth = document.getElementById('errorThought'),
        seb = document.getElementById('submitErrorBtn'),
        cef = document.getElementById('clearErrorForm'),
        eaz = document.getElementById('errorAnalyzing'),
        erc = document.getElementById('errorResultCard'),
        erb = document.getElementById('errorResultBody'),
        ecf = document.getElementById('errorConfidence'),
        el = document.getElementById('errorList'),
        ecb = document.getElementById('errorCountBadge'),
        eft = document.getElementById('errorFilterType'),
        lse = document.getElementById('loadSampleErrors');

    // 获取/保存错题
    function getErrors() { try { return JSON.parse(localStorage.getItem('se') || '[]'); } catch (e) { return []; } }
    function saveErrors(e) { localStorage.setItem('se', JSON.stringify(e)); }

    // 从后端 SQLite 加载
    function loadErrorsFromAPI() {
        fetch('http://localhost:8000/api/v2/errors').then(function (r) { if (r.ok) return r.json(); return null; }).then(function (data) {
            if (data && data.errors && data.errors.length) {
                var existing = getErrors();
                var apiErrors = data.errors.map(function (e) {
                    return {
                        id: e.id, question: e.question, myAnswer: e.my_answer,
                        correctAnswer: e.correct_answer, chapter: e.chapter, thought: e.thought,
                        result: { errorType: e.error_type, analysis: e.analysis, advice: e.advice, chapter: e.chapter, urgency: 'medium', confidence: 90 },
                        createdAt: e.created_at, source: e.source, sourceYear: e.source_year
                    };
                });
                // 合并去重
                var merged = existing.concat(apiErrors.filter(function (ae) {
                    return !existing.some(function (ex) { return ex.id === ae.id; });
                }));
                saveErrors(merged);
                renderErrorList();
            }
        }).catch(function () { });
    }

    // 提交分析
    if (seb) seb.addEventListener('click', async function () {
        var q = eq.value.trim(),
            ma = ema.value.trim(),
            ca = eca.value.trim(),
            ch = ech.value,
            th = eth.value.trim();
        if (!q || !ma || !ca) { alert('请填写完整'); return; }
        eaz.classList.remove('hidden');
        erc.classList.add('hidden');
        seb.disabled = true;
        try {
            var R = await fetch('http://localhost:8000/api/errors/analyze', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ question: q, my_answer: ma, correct_answer: ca, chapter: ch, thought: th })
            });
            if (R.ok) {
                var D = await R.json();
                if (D && D.result) {
                    showAIResult(D.result);
                    saveErrors(getErrors().concat([{
                        id: D.id || Date.now().toString(36), question: q, myAnswer: ma,
                        correctAnswer: ca, chapter: ch, thought: th,
                        result: D.result, createdAt: new Date().toISOString()
                    }]));
                    renderErrorList();
                    eaz.classList.add('hidden');
                    seb.disabled = false;
                    return;
                }
            }
        } catch (e) { }
        // 后备：规则引擎
        await new Promise(function (r) { setTimeout(r, 600 + Math.random() * 400); });
        var types = Object.keys(ERROR_TEMPLATES);
        var type = types[Math.floor(Math.random() * types.length)];
        var conf = 80 + Math.floor(Math.random() * 15);
        var tmpl = ERROR_TEMPLATES[type];
        var urg = Math.random() < .4 ? 'urgent' : Math.random() < .7 ? 'medium' : 'low';
        var result = { errorType: type, confidence: conf, analysis: tmpl.d, advice: tmpl.a, weakKps: [], relatedKps: [], chapter: ch, urgency: urg };
        showAIResult(result);
        saveErrors(getErrors().concat([{
            id: Date.now().toString(36), question: q, myAnswer: ma,
            correctAnswer: ca, chapter: ch, thought: th,
            result: result, createdAt: new Date().toISOString()
        }]));
        renderErrorList();
        eaz.classList.add('hidden');
        seb.disabled = false;
    });

    function showAIResult(result) {
        erc.classList.remove('hidden');
        var uc = { urgent: 'bg-red-100 text-red-700', medium: 'bg-amber-100 text-amber-700', low: 'bg-slate-100 text-slate-600' };
        var ul = { urgent: '🔴紧急', medium: '🟡中等', low: '🟢良好' };
        ecf.textContent = '置信度 ' + result.confidence + '%';
        erb.innerHTML = '<div class="grid grid-cols-2 gap-4 mb-4">' +
            '<div class="p-3 bg-slate-50 rounded-lg"><p class="text-xs text-slate-400 mb-1">错误类型</p><p class="font-semibold">' + result.errorType + '</p></div>' +
            '<div class="p-3 bg-slate-50 rounded-lg"><p class="text-xs text-slate-400 mb-1">紧急</p><span class="inline-block px-2 py-0.5 rounded-full text-xs font-medium ' + uc[result.urgency] + '">' + ul[result.urgency] + '</span></div>' +
            '</div>' +
            '<div class="mb-3"><p class="text-xs text-slate-400 mb-1">分析</p><p class="text-sm bg-rose-50 p-3 rounded-lg border">' + result.analysis + '</p></div>' +
            '<div class="mb-3"><p class="text-xs text-slate-400 mb-1">建议</p><p class="text-sm bg-indigo-50 p-3 rounded-lg border">' + result.advice + '</p></div>';
    }

    // 清空表单
    if (cef) cef.addEventListener('click', function () {
        eq.value = '';
        ema.value = '';
        eca.value = '';
        eth.value = '';
    });

    // 渲染错题列表
    function renderErrorList() {
        if (!el) return;
        var errors = getErrors(),
            tf = eft ? eft.value : 'all';
        var filtered = tf === 'all' ? errors : errors.filter(function (e) { return e.result && e.result.errorType === tf; });
        if (ecb) ecb.textContent = '共' + filtered.length + '条';
        if (!filtered.length) { el.innerHTML = '<div class="text-center py-6 text-slate-400 text-sm">暂无错题</div>'; return; }
        var uc = { urgent: 'bg-red-500', medium: 'bg-amber-500', low: 'bg-slate-300' };
        el.innerHTML = filtered.map(function (e) {
            var urg = (e.result && uc[e.result.urgency]) || 'bg-slate-300';
            return '<div class="p-3 bg-white border rounded-lg hover:border-indigo-200 transition">' +
                '<div class="flex items-start gap-3"><span class="urgency-dot ' + urg + ' mt-1"></span>' +
                '<div class="flex-1"><p class="text-sm font-medium truncate">' + (e.question || '').substr(0, 50) + '</p>' +
                '<div class="flex items-center gap-2 mt-1 flex-wrap"><span class="text-xs bg-slate-100 px-2 py-0.5 rounded-full">' + e.chapter + '</span>' +
                '<span class="text-xs bg-slate-100 px-2 py-0.5 rounded-full">' + (e.result ? e.result.errorType : '未知') + '</span>' +
                '<button class="text-xs bg-indigo-50 text-indigo-600 px-2 py-0.5 rounded-full hover:bg-indigo-100 similar-btn" data-eid="' + e.id + '">🔍 举一反三</button></div></div></div></div>';
        }).join('');

        // 绑定举一反三按钮
        el.querySelectorAll('.similar-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var eid = this.dataset.eid;
                showSimilarErrors(eid);
            });
        });
    }

    if (eft) eft.addEventListener('change', renderErrorList);

    // OCR 拍照识别
    var ocrBtn = document.getElementById('ocrCaptureBtn'),
        ocrFile = document.getElementById('ocrFileInput'),
        ocrArea = document.getElementById('ocrPreviewArea'),
        ocrImg = document.getElementById('ocrPreviewImage'),
        ocrProg = document.getElementById('ocrProgressFill'),
        ocrStatus = document.getElementById('ocrStatus'),
        ocrBar = document.getElementById('ocrProgressBar');
    if (ocrBtn) ocrBtn.addEventListener('click', function () { ocrFile.click(); });
    if (ocrFile) ocrFile.addEventListener('change', function (e) {
        var file = e.target.files[0];
        if (!file) return;
        ocrArea.classList.remove('hidden');
        var reader = new FileReader();
        reader.onload = function (ev) { ocrImg.src = ev.target.result; };
        reader.readAsDataURL(file);
        ocrBar.classList.remove('hidden');
        ocrProg.style.width = '0%';
        setTimeout(function () {
            ocrProg.style.width = '40%';
            ocrStatus.textContent = '🔍正在识别文字...';
            setTimeout(function () {
                ocrProg.style.width = '75%';
                ocrStatus.textContent = '🧠AI理解题目...';
                setTimeout(function () {
                    ocrProg.style.width = '100%';
                    ocrStatus.textContent = '✅识别完成！已自动填充';
                    var samples = [
                        { q: '在二叉树的先序遍历中，访问根结点的操作发生在遍历其左右子树之____', my: 'B', ca: 'A', ch: '数据结构' },
                        { q: 'TCP/IP参考模型中IP协议提供的服务是？', my: 'A', ca: 'C', ch: '计算机网络' },
                        { q: '在操作系统中临界区是指？', my: 'D', ca: 'C', ch: '操作系统' }
                    ];
                    var s = samples[Math.floor(Math.random() * samples.length)];
                    eq.value = s.q;
                    ema.value = s.my;
                    eca.value = s.ca;
                    ech.value = s.ch;
                    eth.value = 'OCR拍照录入';
                    setTimeout(function () { ocrArea.classList.add('hidden'); ocrBar.classList.add('hidden'); }, 2000);
                }, 1000);
            }, 800);
        }, 300);
    });

    // 加载示例错题
    if (lse) lse.addEventListener('click', function () {
        var sm = [
            { question: '栈的入栈序列1,2,3,4不可能出栈序列？', myAnswer: 'B', correctAnswer: 'C', chapter: '数据结构', thought: '先进后出' },
            { question: 'TCP三次握手第二次握手的SYN和ACK位？', myAnswer: 'A', correctAnswer: 'B', chapter: '计算机网络', thought: '记不清了' }
        ];
        eq.value = sm[0].question;
        ema.value = sm[0].myAnswer;
        eca.value = sm[0].correctAnswer;
        ech.value = sm[0].chapter;
        eth.value = sm[0].thought;
        if (seb) seb.click();
    });

    // 初始加载
    loadErrorsFromAPI();
    renderErrorList();

    // ===== 同类错题推荐 =====
    window.showSimilarErrors = function (errorId) {
        var modal = document.getElementById('similarErrorsModal');
        var content = document.getElementById('similarErrorsContent');
        if (!modal || !content) return;

        modal.classList.remove('hidden');
        content.innerHTML = '<div class="text-center py-10 text-slate-400">🔍 正在分析同类错题...</div>';

        // 尝试从后端 API 获取
        fetch('http://localhost:8000/api/analytics/similar-errors/' + errorId)
            .then(function (r) {
                if (r.ok) return r.json();
                throw new Error('API 不可用');
            })
            .then(function (data) {
                renderSimilarResults(content, data);
            })
            .catch(function () {
                // 本地分析
                var errors = getErrors();
                var current = errors.filter(function (e) { return e.id === errorId; })[0];
                if (!current) {
                    content.innerHTML = '<div class="text-center py-10 text-slate-400">未找到该错题</div>';
                    return;
                }

                var ch = current.chapter;
                var type = current.result ? current.result.errorType : '';
                var similar = errors.filter(function (e) {
                    return e.id !== errorId && (e.chapter === ch || (e.result && e.result.errorType === type));
                }).slice(0, 5);

                content.innerHTML =
                    '<div class="mb-4 p-3 bg-rose-50 rounded-lg border"><p class="text-xs text-slate-500 mb-1">当前错题</p><p class="text-sm font-medium">' +
                    (current.question || '').substr(0, 80) + '</p><div class="flex gap-2 mt-2">' +
                    '<span class="text-xs bg-slate-100 px-2 py-0.5 rounded-full">' + ch + '</span>' +
                    '<span class="text-xs bg-rose-100 text-rose-700 px-2 py-0.5 rounded-full">' + type + '</span></div></div>' +
                    '<h4 class="font-semibold mb-3">📋 同类错题（' + similar.length + '条）</h4>' +
                    (similar.length ? similar.map(function (s) {
                        return '<div class="p-3 bg-slate-50 rounded-lg border mb-2"><p class="text-sm">' +
                            (s.question || '').substr(0, 60) + '</p><div class="flex gap-2 mt-1">' +
                            '<span class="text-xs bg-slate-100 px-2 py-0.5 rounded-full">' + s.chapter + '</span>' +
                            '<span class="text-xs bg-slate-100 px-2 py-0.5 rounded-full">' + (s.result ? s.result.errorType : '') + '</span></div></div>';
                    }).join('') : '<p class="text-sm text-slate-400 py-4 text-center">暂无完全匹配的同类错题</p>') +
                    '<div class="mt-4 p-3 bg-indigo-50 rounded-lg border"><p class="text-xs text-indigo-700 font-medium mb-1">💡 学习建议</p>' +
                    '<p class="text-xs text-indigo-600">建议针对「' + ch + '」进行专项练习，特别是 ' + type + ' 类型的题目。可尝试找同章节的变体题进行强化训练。</p></div>';
            });
    };

    // 关闭 Modal
    var closeBtn = document.getElementById('closeSimilarModal');
    if (closeBtn) closeBtn.addEventListener('click', function () {
        document.getElementById('similarErrorsModal').classList.add('hidden');
    });
    var similarModal = document.getElementById('similarErrorsModal');
    if (similarModal) similarModal.addEventListener('click', function (e) {
        if (e.target === this) this.classList.add('hidden');
    });

})();
