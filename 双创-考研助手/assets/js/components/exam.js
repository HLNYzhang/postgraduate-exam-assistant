/**
 * 智学伴 · 考试模块
 * 408 真题在线答题、自动评分、历史记录
 */
(function () {
    'use strict';

    var examPapers = [];
    var currentExam = null,
        currentQs = [],
        currentIdx = 0,
        answers = {},
        examTimer = null,
        timeLeft = 2700,
        examSubmitted = false;

    // ===== 试卷管理 =====
    function loadExamPapers() {
        var s = localStorage.getItem('ep');
        if (s) try { return JSON.parse(s); } catch (e) { }
        return [];
    }

    window.renderExamPapers = function () {
        var con = document.getElementById('examPaperList'),
            cnt = document.getElementById('examPaperCount'),
            qcnt = document.getElementById('examTotalQCount');
        if (!con) return;
        // 从后端加载
        fetch('http://localhost:8000/api/exams').then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data && data.papers) {
                localStorage.setItem('ep', JSON.stringify(data.papers));
                data.papers.forEach(function (p) {
                    fetch('http://localhost:8000/api/exams/' + p.year).then(function (r2) {
                        if (r2.ok) return r2.json();
                        return null;
                    }).then(function (full) {
                        if (full) localStorage.setItem('ef_' + p.year, JSON.stringify(full));
                    });
                });
            }
            renderExamList(con, cnt, qcnt);
        }).catch(function () { renderExamList(con, cnt, qcnt); });
    };

    function renderExamList(con, cnt, qcnt) {
        examPapers = loadExamPapers();
        // 后备：使用内置数据
        if (!examPapers.length) {
            EXAM_QUESTIONS.forEach(function (p) {
                localStorage.setItem('ef_' + p.year, JSON.stringify(p));
            });
            localStorage.setItem('ep', JSON.stringify(EXAM_QUESTIONS.map(function (p) {
                return { year: p.year, title: p.title, sc: (p.q || []).length };
            })));
            examPapers = loadExamPapers();
        }
        if (cnt) cnt.textContent = examPapers.length;
        if (qcnt) qcnt.textContent = examPapers.reduce(function (s, p) { return s + (p.sc || 0); }, 0);
        if (!examPapers.length) {
            con.innerHTML = '<div class="text-center py-8 text-slate-400">暂无真题，点击加载或启动后端</div>';
            return;
        }
        con.innerHTML = examPapers.map(function (p) {
            return '<div class="p-4 bg-white border rounded-xl hover:border-indigo-200 transition">' +
                '<div class="flex items-center justify-between">' +
                '<div class="flex items-center gap-3">' +
                '<div class="w-10 h-10 rounded-lg bg-indigo-100 text-indigo-700 flex items-center justify-center font-bold">' + p.year + '</div>' +
                '<div><p class="text-sm font-semibold">' + p.title + '</p><p class="text-xs text-slate-400">📝' + (p.sc || p.qty || 40) + '题</p></div></div>' +
                '<button class="start-exam text-sm bg-indigo-100 hover:bg-indigo-200 text-indigo-700 px-4 py-2 rounded-lg font-medium" data-yr="' + p.year + '">开始答题▶</button></div></div>';
        }).join('');
        con.querySelectorAll('.start-exam').forEach(function (b) {
            b.addEventListener('click', function () { startExam(parseInt(this.dataset.yr)); });
        });
    }

    // ===== 开始考试 =====
    function startExam(year) {
        var stored = localStorage.getItem('ef_' + year);
        currentExam = stored ? JSON.parse(stored) : EXAM_QUESTIONS.filter(function (p) { return p.year === year; })[0];
        if (!currentExam) return;
        currentQs = (currentExam.q || []).map(function (q) { return { q: q, type: 'choice' }; })
            .concat((currentExam.cq || []).map(function (q) { return { q: q, type: 'comp' }; }));
        answers = {};
        currentIdx = 0;
        examSubmitted = false;
        timeLeft = currentQs.length > 40 ? 60 * 60 : 45 * 60;
        document.getElementById('examTitle').textContent = currentExam.title;
        document.getElementById('examSubtitle').textContent = '选择题' + (currentExam.q ? currentExam.q.length : 0) + '题+综合' + (currentExam.cq ? currentExam.cq.length : 0) + '题';
        // 切换到答题标签
        document.querySelectorAll('.ex-subtab').forEach(function (b) {
            b.classList.remove('text-indigo-600', 'border-indigo-600');
            b.classList.add('text-slate-500', 'border-transparent');
        });
        document.querySelector('.ex-subtab[data-sub="exam"]').classList.add('text-indigo-600', 'border-indigo-600');
        document.querySelectorAll('.sub-panel').forEach(function (p) { p.classList.add('hidden'); });
        document.getElementById('subExam').classList.remove('hidden');
        document.getElementById('noExamSelected').classList.add('hidden');
        document.getElementById('questionArea').classList.remove('hidden');
        renderQ(0);
        renderNav();
        updateAnsweredCount();
        if (examTimer) clearInterval(examTimer);
        startTimer();
    }

    function renderQ(idx) {
        try {
            var q = currentQs[idx];
            if (!q) return;
            currentIdx = idx;
            var Q = q.q;
            if (!Q) { document.getElementById('questionStem').textContent = '题目数据加载失败'; return; }
            document.getElementById('questionNumber').textContent = (q.type === 'comp' ? '📝综合' : '🔘选择') + '第' + (Q.id || idx + 1) + '题';
            document.getElementById('questionStem').textContent = Q.s || Q.stem || '';
            document.getElementById('questionProgress').textContent = (idx + 1) + '/' + currentQs.length;
            var oc = document.getElementById('questionOptions');
            if (q.type === 'comp') {
                var saved = answers[idx] || '';
                oc.innerHTML = '<div class="p-4 bg-amber-50 rounded-xl border border-amber-200">' +
                    '<p class="text-xs font-medium text-amber-700 mb-1">📝请在此输入解答</p>' +
                    '<textarea id="compAns" rows="5" class="w-full border border-amber-200 rounded-lg px-3 py-2 text-sm outline-none bg-white resize-none">' + saved + '</textarea></div>';
                setTimeout(function () {
                    var ta = document.getElementById('compAns');
                    if (ta) ta.addEventListener('input', function () {
                        answers[currentIdx] = this.value;
                        updateAnsweredCount();
                        renderNav();
                    });
                }, 50);
            } else {
                var opts = Q.o || Q.options || [];
                oc.innerHTML = opts.map(function (o) {
                    var sel = answers[idx] === o.l;
                    return '<div class="q-option flex items-center gap-3 p-3 rounded-xl ' +
                        (sel ? 'selected border-indigo-300 bg-indigo-50/30' : 'border-slate-200') +
                        '" data-opt="' + o.l + '">' +
                        '<div class="q-radio ' + (sel ? 'bg-indigo-600 text-white border-indigo-600' : '') + '">' + o.l + '</div>' +
                        '<span class="text-sm text-slate-700">' + o.t + '</span></div>';
                }).join('');
                oc.querySelectorAll('.q-option').forEach(function (el) {
                    el.addEventListener('click', function () {
                        if (examSubmitted) return;
                        answers[currentIdx] = this.dataset.opt;
                        renderQ(currentIdx);
                        renderNav();
                        updateAnsweredCount();
                    });
                });
            }
            document.getElementById('prevQuestionBtn').style.visibility = idx > 0 ? 'visible' : 'hidden';
            document.getElementById('nextQuestionBtn').textContent = idx < currentQs.length - 1 ? '下一题▶' : '📋完成';
        } catch (e) { console.error('renderQ error:', e); }
    }

    function renderNav() {
        var grid = document.getElementById('questionNavGrid');
        if (!grid) return;
        grid.innerHTML = currentQs.map(function (q, i) {
            var cls = 'q-nav-item';
            if (answers[i]) cls += ' answered';
            if (i === currentIdx && !examSubmitted) cls += ' current';
            if (q.type === 'comp') cls += ' bg-amber-50 border-amber-200';
            return '<div class="' + cls + '" data-idx="' + i + '" title="' + (q.type === 'comp' ? '综合题' : '选择题') + '">' + (i + 1) + '</div>';
        }).join('');
        grid.querySelectorAll('.q-nav-item').forEach(function (el) {
            el.addEventListener('click', function () {
                if (examSubmitted) return;
                renderQ(parseInt(this.dataset.idx));
                renderNav();
            });
        });
    }

    function updateAnsweredCount() {
        document.getElementById('examAnsweredCount').textContent = Object.keys(answers).length + '/' + currentQs.length;
    }

    function startTimer() {
        if (examTimer) clearInterval(examTimer);
        var d = document.getElementById('examTimerDisplay');
        examTimer = setInterval(function () {
            timeLeft--;
            var m = Math.floor(timeLeft / 60),
                s = timeLeft % 60;
            d.textContent = String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
            if (timeLeft <= 300) d.className = 'text-xl font-bold text-red-500 exam-timer';
            if (timeLeft <= 0) { clearInterval(examTimer); alert('时间到！'); submitExam(); }
        }, 1000);
    }

    // ===== 提交考试 =====
    function submitExam() {
        if (examSubmitted) return;
        var un = currentQs.length - Object.keys(answers).length;
        if (un > 0 && !confirm('还有' + un + '题未作答，确定提交？')) return;
        examSubmitted = true;
        if (examTimer) clearInterval(examTimer);
        var year = currentExam.year;
        fetch('http://localhost:8000/api/exams/' + year + '/submit', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ answers: answers })
        }).then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data && data.results) showExamResults(data, data.results);
            else showExamResultsLocal();
        }).catch(function () { showExamResultsLocal(); });
    }

    function showExamResults(data, results) {
        var score = data.score,
            correct = data.correct,
            total = data.total;
        var html = '<div class="text-center py-4 border-b mb-4">' +
            '<div class="text-5xl mb-2">' + (score >= 80 ? '🎉' : '💪') + '</div>' +
            '<p class="text-2xl font-bold">' + score + '分</p>' +
            '<p class="text-sm text-slate-500 mt-1">正确 ' + correct + '/' + total + '</p>' +
            '<div class="max-w-xs mx-auto mt-4 bg-slate-100 rounded-full h-2"><div class="bg-indigo-600 h-2 rounded-full" style="width:' + score + '%"></div></div>' +
            '<p class="text-xs text-slate-400 mt-2">已保存到历史记录</p></div>';
        html += '<div class="space-y-3 max-h-[500px] overflow-y-auto">';
        results.forEach(function (r, i) {
            var isCorrect = r.is_correct,
                icon = isCorrect ? '✅' : '❌',
                color = isCorrect ? 'bg-emerald-50 border-emerald-200' : 'bg-red-50 border-red-200',
                badge = isCorrect ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700',
                label = isCorrect ? '正确' : '错误';
            html += '<div class="p-3 rounded-xl border ' + color + '">' +
                '<div class="flex items-start gap-2"><span class="text-lg shrink-0">' + icon + '</span>' +
                '<div class="flex-1"><div class="flex items-center gap-2 mb-1">' +
                '<span class="text-xs font-semibold">' + (r.type === 'comp' ? '📝综合' : '🔘选择') + '第' + (r.id || (i + 1)) + '题</span>' +
                '<span class="text-xs px-2 py-0.5 rounded-full ' + badge + '">' + label + '</span></div>' +
                '<p class="text-sm text-slate-700 mb-1">' + (r.stem || '').substring(0, 120) + '</p>';
            if (r.options && r.options.length) {
                html += '<div class="text-xs text-slate-500 mb-1">选项: ' + r.options.map(function (o) { return o.l + '.' + o.t; }).join(' | ') + '</div>';
            }
            html += '<div class="text-xs"><span class="text-slate-500">你的答案: </span>' +
                '<span class="font-medium' + (isCorrect ? ' text-emerald-700' : ' text-red-600') + '">' + (r.user_answer || '未作答') + '</span>';
            if (!isCorrect) {
                html += '<span class="ml-3 text-slate-500">正确答案: </span><span class="font-medium text-green-700">' + (r.correct_answer || '') + '</span>';
            }
            html += '</div>';
            if (r.explanation) {
                html += '<details class="mt-2"><summary class="text-xs text-indigo-600 cursor-pointer hover:text-indigo-800">📖 查看解析</summary>' +
                    '<p class="text-xs text-slate-600 mt-1 p-2 bg-indigo-50 rounded-lg">' + r.explanation.substring(0, 300) + '</p></details>';
            }
            html += '</div></div></div>';
        });
        html += '</div>';
        html += '<div class="mt-4 flex gap-2 justify-center"><button onclick="window.location.reload()" class="text-sm bg-indigo-100 text-indigo-700 px-4 py-2 rounded-lg hover:bg-indigo-200">🔄再来一次</button></div>';
        document.getElementById('questionArea').innerHTML = html;
    }

    function showExamResultsLocal() {
        var correct = 0;
        currentQs.forEach(function (q, i) {
            var ca = q.q.a || q.q.answer;
            if (answers[i] === ca) correct++;
        });
        var score = Math.round(correct / currentQs.length * 100);
        document.getElementById('questionArea').innerHTML =
            '<div class="text-center py-4">' +
            '<div class="text-5xl mb-2">' + (score >= 80 ? '🎉' : '💪') + '</div>' +
            '<p class="text-2xl font-bold">' + score + '分</p>' +
            '<p class="text-sm text-slate-500 mt-1">正确' + correct + '/' + currentQs.length + '</p>' +
            '<div class="max-w-xs mx-auto mt-4 bg-slate-100 rounded-full h-2"><div class="bg-indigo-600 h-2 rounded-full" style="width:' + score + '%"></div></div>' +
            '<p class="text-xs text-slate-400 mt-2">⚠️ 未连接到后端，结果未保存</p>' +
            '<div class="mt-4 flex gap-2 justify-center"><button onclick="window.location.reload()" class="text-sm bg-indigo-100 text-indigo-700 px-4 py-2 rounded-lg">🔄再来一次</button></div></div>';
    }

    // ===== 事件绑定 =====
    document.getElementById('prevQuestionBtn').addEventListener('click', function () {
        if (currentIdx > 0 && !examSubmitted) { renderQ(currentIdx - 1);
            renderNav(); }
    });
    document.getElementById('nextQuestionBtn').addEventListener('click', function () {
        if (currentIdx < currentQs.length - 1) { renderQ(currentIdx + 1);
            renderNav(); } else if (!examSubmitted) submitExam();
    });
    document.getElementById('submitExamBtn').addEventListener('click', submitExam);
    document.getElementById('resetExamBtn').addEventListener('click', function () {
        if (confirm('重做？')) {
            answers = {};
            currentIdx = 0;
            examSubmitted = false;
            timeLeft = 45 * 60;
            renderQ(0);
            renderNav();
            updateAnsweredCount();
            if (examTimer) clearInterval(examTimer);
            startTimer();
        }
    });
    document.getElementById('loadRealExamBtn').addEventListener('click', function () {
        // 从后端加载
        fetch('http://localhost:8000/api/exams').then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data && data.papers) {
                localStorage.setItem('ep', JSON.stringify(data.papers));
                data.papers.forEach(function (p) {
                    fetch('http://localhost:8000/api/exams/' + p.year).then(function (r2) {
                        if (r2.ok) return r2.json();
                        return null;
                    }).then(function (full) {
                        if (full) localStorage.setItem('ef_' + p.year, JSON.stringify(full));
                    });
                });
                renderExamList(document.getElementById('examPaperList'), document.getElementById('examPaperCount'), document.getElementById('examTotalQCount'));
                return;
            }
        }).catch(function () { });
        // 后备
        EXAM_QUESTIONS.forEach(function (p) { localStorage.setItem('ef_' + p.year, JSON.stringify(p)); });
        localStorage.setItem('ep', JSON.stringify(EXAM_QUESTIONS.map(function (p) {
            return { year: p.year, title: p.title, sc: (p.q || []).length };
        })));
        renderExamList(document.getElementById('examPaperList'), document.getElementById('examPaperCount'), document.getElementById('examTotalQCount'));
    });

    // 子标签切换
    document.querySelectorAll('.ex-subtab').forEach(function (btn) {
        btn.addEventListener('click', function () {
            document.querySelectorAll('.ex-subtab').forEach(function (b) {
                b.classList.remove('text-indigo-600', 'border-indigo-600');
                b.classList.add('text-slate-500', 'border-transparent');
            });
            this.classList.add('text-indigo-600', 'border-indigo-600');
            this.classList.remove('text-slate-500', 'border-transparent');
            document.querySelectorAll('.sub-panel').forEach(function (p) { p.classList.add('hidden'); });
            var target = document.getElementById('sub' + this.dataset.sub.charAt(0).toUpperCase() + this.dataset.sub.slice(1));
            if (target) target.classList.remove('hidden');
            if (this.dataset.sub === 'history') loadExamHistory();
        });
    });

    // ===== 考试历史 =====
    window.loadExamHistory = function () {
        fetch('http://localhost:8000/api/exam-history').then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            var con = document.getElementById('examHistoryList');
            if (data && data.history && data.history.length) {
                var html = '';
                data.history.forEach(function (h) {
                    var d = new Date(h.created_at);
                    var dateStr = d.getFullYear() + '-' + (d.getMonth() + 1) + '-' + d.getDate() + ' ' + d.getHours() + ':' + String(d.getMinutes()).padStart(2, '0');
                    html += '<div class="p-4 bg-white border rounded-xl hover:border-indigo-200 transition cursor-pointer history-item" data-id="' + h.id + '">' +
                        '<div class="flex items-center justify-between">' +
                        '<div class="flex items-center gap-3"><div class="w-10 h-10 rounded-lg bg-indigo-100 text-indigo-700 flex items-center justify-center font-bold">' + h.year + '</div>' +
                        '<div><p class="text-sm font-semibold">' + h.title + '</p><p class="text-xs text-slate-400">' + dateStr + '</p></div></div>' +
                        '<div class="text-right"><p class="text-lg font-bold ' + (h.score >= 60 ? 'text-indigo-600' : 'text-rose-600') + '">' + h.score + '分</p>' +
                        '<p class="text-xs text-slate-400">' + h.correct_q + '/' + h.total_q + '正确</p></div></div></div>';
                });
                con.innerHTML = html;
                con.querySelectorAll('.history-item').forEach(function (el) {
                    el.addEventListener('click', function () { viewHistoryDetail(this.dataset.id); });
                });
            } else {
                con.innerHTML = '<div class="text-center py-12 text-slate-400 text-sm">暂无历史记录</div>';
            }
        }).catch(function () {
            document.getElementById('examHistoryList').innerHTML = '<div class="text-center py-12 text-slate-400 text-sm">⚠️ 无法加载历史记录（后端未启动）</div>';
        });
    };

    function viewHistoryDetail(id) {
        fetch('http://localhost:8000/api/exam-history/' + id).then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (!data) return;
            document.getElementById('historyDetailTitle').textContent = data.title + ' - 详情';
            var results = data.results || [];
            var html = '<div class="mb-4 p-4 bg-slate-50 rounded-xl">' +
                '<div class="flex items-center justify-between">' +
                '<div><p class="text-3xl font-bold ' + (data.score >= 60 ? 'text-indigo-600' : 'text-rose-600') + '">' + data.score + '分</p>' +
                '<p class="text-sm text-slate-500">正确 ' + data.correct_q + '/' + data.total_q + '</p></div>' +
                '<p class="text-xs text-slate-400">' + data.created_at + '</p></div></div>';
            html += '<div class="space-y-3">';
            results.forEach(function (r, i) {
                var isCorrect = r.is_correct,
                    icon = isCorrect ? '✅' : '❌',
                    color = isCorrect ? 'bg-emerald-50 border-emerald-200' : 'bg-red-50 border-red-200',
                    badge = isCorrect ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700',
                    label = isCorrect ? '正确' : '错误';
                html += '<div class="p-3 rounded-xl border ' + color + '">' +
                    '<div class="flex items-start gap-2"><span class="text-lg shrink-0">' + icon + '</span>' +
                    '<div class="flex-1"><div class="flex items-center gap-2 mb-1">' +
                    '<span class="text-xs font-semibold">' + (r.type === 'comp' ? '📝综合' : '🔘选择') + '第' + (r.id || (i + 1)) + '题</span>' +
                    '<span class="text-xs px-2 py-0.5 rounded-full ' + badge + '">' + label + '</span></div>' +
                    '<p class="text-sm text-slate-700 mb-1">' + (r.stem || '').substring(0, 120) + '</p>' +
                    '<div class="text-xs"><span class="text-slate-500">你的答案: </span>' +
                    '<span class="font-medium' + (isCorrect ? ' text-emerald-700' : ' text-red-600') + '">' + (r.user_answer || '未作答') + '</span>';
                if (!isCorrect) {
                    html += '<span class="ml-3 text-slate-500">正确答案: </span><span class="font-medium text-green-700">' + (r.correct_answer || '') + '</span>';
                }
                html += '</div>';
                if (r.explanation) {
                    html += '<details class="mt-2"><summary class="text-xs text-indigo-600 cursor-pointer">📖 查看解析</summary>' +
                        '<p class="text-xs text-slate-600 mt-1 p-2 bg-indigo-50 rounded-lg">' + r.explanation.substring(0, 200) + '</p></details>';
                }
                html += '</div></div></div>';
            });
            html += '</div>';
            document.getElementById('historyDetailContent').innerHTML = html;
            document.getElementById('historyDetailModal').classList.remove('hidden');
        }).catch(function () { alert('加载失败'); });
    }

})();
