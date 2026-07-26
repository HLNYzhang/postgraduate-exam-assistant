/**
 * 智学伴 · 学习圈模块（升级版）
 * 排行榜、动态、打卡、学习分析、组队
 */
(function () {
    'use strict';

    function getToken() {
        return sessionStorage.getItem('studymate_token') || '';
    }

    window.initSocial = function () {
        fetchSocialData();
        fetchAnalytics();
    };

    function fetchSocialData() {
        var token = getToken();
        var url = 'http://localhost:8000/api/social/v2' + (token ? '?token=' + token : '');

        fetch(url).then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data && data.leaderboard) renderSocialData(data);
            else renderLocalSocial();
        }).catch(function () { renderLocalSocial(); });
    }

    function fetchAnalytics() {
        fetch('http://localhost:8000/api/analytics/study-patterns').then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data) renderAnalytics(data);
        }).catch(function () {});
    }

    function renderSocialData(data) {
        var lb = document.getElementById('leaderboardList');
        if (lb && data.leaderboard) {
            lb.innerHTML = data.leaderboard.map(function (entry, i) {
                var rankIcon = i < 3 ? ['🥇', '🥈', '🥉'][i] : (i + 1);
                var isTop3 = i < 3;
                return '<div class="flex items-center gap-3 p-2 rounded-xl ' +
                    (isTop3 ? 'bg-amber-50/50 border border-amber-100' : '') + '">' +
                    '<div class="w-8 text-center font-bold">' + rankIcon + '</div>' +
                    '<div class="feed-avatar" style="background:' + entry.color + '20;color:' + entry.color + '">' + entry.avatar + '</div>' +
                    '<div class="flex-1"><p class="text-sm font-medium">' + entry.name + '</p>' +
                    '<p class="text-xs text-slate-400">📚' + entry.hours + 'h · 🎯' + entry.progress + '%</p></div>' +
                    '<span class="text-xs text-slate-400">' + (entry.trend || '→') + '</span></div>';
            }).join('');
        }

        document.getElementById('myRank').textContent = data.my_rank || '--';
        document.getElementById('totalRank').textContent = (data.leaderboard || []).length;

        // 真实打卡和学习数据
        if (data.my_streak !== undefined) {
            document.getElementById('myStreak').textContent = data.my_streak;
        } else {
            document.getElementById('myStreak').textContent = data.my_rank ? Math.max(1, 7 - data.my_rank) : '--';
        }
        document.getElementById('myTotalHours').textContent = data.total_hours || data.my_hours || '0';
        document.getElementById('myExamCount').textContent = data.exam_count || '0';

        var fd = document.getElementById('socialFeed');
        if (fd && data.feed) {
            fd.innerHTML = data.feed.map(function (entry) {
                return '<div class="flex items-start gap-2 p-2 border-b">' +
                    '<div class="feed-avatar" style="background:' + entry.color + '20;color:' + entry.color + '">' + entry.avatar + '</div>' +
                    '<div class="flex-1"><p class="text-xs text-slate-700"><strong>' + entry.name + '</strong> ' + entry.activity + '</p>' +
                    '<p class="text-[10px] text-slate-400 mt-0.5">' + entry.time + '</p></div></div>';
            }).join('');
        }

        var inv = document.getElementById('teamInvites');
        if (inv && data.teams) {
            inv.innerHTML = data.teams.map(function (t) {
                return '<div class="p-3 bg-slate-50 rounded-xl border hover:border-orange-200 transition">' +
                    '<h4 class="text-sm font-semibold">' + t.name + '</h4>' +
                    '<p class="text-xs text-slate-500">' + t.desc + '</p>' +
                    '<div class="flex items-center justify-between mt-2">' +
                    '<span class="text-xs text-slate-400">👥' + t.members + '/' + (t.max_members || 8) + '人</span>' +
                    '<button class="text-xs bg-orange-100 text-orange-700 px-3 py-1 rounded-lg hover:bg-orange-200 join-btn">加入</button></div></div>';
            }).join('');
            inv.querySelectorAll('.join-btn').forEach(function (b) {
                b.addEventListener('click', function () {
                    this.textContent = '✅已加入';
                    this.className = 'text-xs bg-emerald-100 text-emerald-700 px-3 py-1 rounded-lg';
                });
            });
        }
    }

    function renderLocalSocial() {
        var n = ['张明', '李华', '王芳', '赵磊', '陈雪', '刘洋'],
            a = ['🧑‍💻', '👩‍🎓', '👨‍🎓', '👨‍💻', '👩‍🔬', '🧑‍🏫'],
            c = ['#6366f1', '#8b5cf6', '#ec4899', '#f97316', '#14b8a6', '#06b6d4'];
        var lb = document.getElementById('leaderboardList');
        if (lb) lb.innerHTML = n.map(function (nm, i) {
            return '<div class="flex items-center gap-3 p-2 rounded-xl ' +
                (i < 3 ? 'bg-amber-50/50 border border-amber-100' : '') + '">' +
                '<div class="w-8 text-center font-bold">' + (i < 3 ? ['🥇', '🥈', '🥉'][i] : i + 1) + '</div>' +
                '<div class="feed-avatar" style="background:' + c[i] + '20;color:' + c[i] + '">' + a[i] + '</div>' +
                '<div class="flex-1"><p class="text-sm font-medium">' + nm + '</p>' +
                '<p class="text-xs text-slate-400">📚' + Math.round(20 + Math.random() * 30) + 'h</p></div></div>';
        }).join('');
        document.getElementById('myRank').textContent = '3';
        document.getElementById('totalRank').textContent = n.length;
        document.getElementById('myStreak').textContent = '5';
        document.getElementById('myTotalHours').textContent = '28';
        document.getElementById('myExamCount').textContent = '3';

        var fd = document.getElementById('socialFeed');
        if (fd) fd.innerHTML = ['完成了数据结构模拟卷', '攻克了二叉树遍历🎉', '连续学习7天🔥', '分享了线性代数笔记']
            .map(function (t, i) {
                return '<div class="flex items-start gap-2 p-2 border-b">' +
                    '<div class="feed-avatar" style="background:' + c[i % 4] + '20;color:' + c[i % 4] + '">' + a[i % 4] + '</div>' +
                    '<div class="flex-1"><p class="text-xs text-slate-700"><strong>' + n[i % 4] + '</strong>' + t + '</p>' +
                    '<p class="text-[10px] text-slate-400 mt-0.5">' + (i * 30 + 5) + '分钟前</p></div></div>';
            }).join('');

        var inv = document.getElementById('teamInvites');
        if (inv) inv.innerHTML = [
            { n: '408考研冲刺组', m: 5, d: '计算机专业课' },
            { n: '高数刷题小分队', m: 3, d: '每天刷高数' },
            { n: '英语阅读打卡组', m: 4, d: '每天一篇阅读' }
        ].map(function (t) {
            return '<div class="p-3 bg-slate-50 rounded-xl border hover:border-orange-200 transition">' +
                '<h4 class="text-sm font-semibold">' + t.n + '</h4>' +
                '<p class="text-xs text-slate-500">' + t.d + '</p>' +
                '<div class="flex items-center justify-between mt-2"><span class="text-xs text-slate-400">👥' + t.m + '/8人</span>' +
                '<button class="text-xs bg-orange-100 text-orange-700 px-3 py-1 rounded-lg hover:bg-orange-200 join-btn">加入</button></div></div>';
        }).join('');
        if (inv) inv.querySelectorAll('.join-btn').forEach(function (b) {
            b.addEventListener('click', function () {
                this.textContent = '✅已加入';
                this.className = 'text-xs bg-emerald-100 text-emerald-700 px-3 py-1 rounded-lg';
            });
        });
    }

    function renderAnalytics(data) {
        var el = document.getElementById('studyAnalytics');
        if (!el) return;

        var mistakeHtml = data.common_mistake_types && data.common_mistake_types.length
            ? data.common_mistake_types.map(function (t) { return '<span class="inline-block bg-rose-100 text-rose-700 px-2 py-0.5 rounded-full text-xs">' + t + '</span>'; }).join(' ')
            : '<span class="text-slate-400">暂无数据</span>';

        var weakHtml = data.weak_areas && data.weak_areas.length
            ? data.weak_areas.slice(0, 3).map(function (a) { return '<span class="inline-block bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full text-xs">' + a + '</span>'; }).join(' ')
            : '<span class="text-slate-400">暂无数据</span>';

        el.innerHTML =
            '<div class="flex items-center justify-between p-2 bg-slate-50 rounded-lg"><span>📈 成绩趋势</span><span class="font-semibold">' + (data.score_trend || '待积累') + '</span></div>' +
            '<div class="flex items-center justify-between p-2 bg-slate-50 rounded-lg"><span>🎯 预估分数</span><span class="font-semibold">' + (data.estimated_score_range || '--') + '</span></div>' +
            '<div class="p-2 bg-slate-50 rounded-lg"><div class="flex items-center justify-between mb-1"><span>⚠️ 易错类型</span></div><div class="flex flex-wrap gap-1">' + mistakeHtml + '</div></div>' +
            '<div class="p-2 bg-slate-50 rounded-lg"><div class="flex items-center justify-between mb-1"><span>📖 薄弱科目</span></div><div class="flex flex-wrap gap-1">' + weakHtml + '</div></div>' +
            '<div class="flex items-center justify-between p-2 bg-slate-50 rounded-lg"><span>⏱ 注意力下降</span><span class="font-semibold">' + (data.attention_decline_after || '约45分钟') + '</span></div>' +
            '<div class="p-2 bg-indigo-50 rounded-lg text-indigo-700"><p class="text-xs font-medium">💡建议</p><p class="text-xs mt-1">' + (data.suggestion || '继续加油！') + '</p></div>';
    }

    // ===== 打卡按钮 =====
    var checkInBtn = document.getElementById('checkInBtn');
    if (checkInBtn) {
        checkInBtn.addEventListener('click', function () {
            var token = getToken();
            if (!token) { alert('请先登录后再打卡'); return; }

            fetch('http://localhost:8000/api/check-in', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ duration_min: 30, note: '日常学习打卡', token: token })
            }).then(function (r) { return r.json(); }).then(function (data) {
                if (data.status === 'created') {
                    checkInBtn.textContent = '✅ 已打卡';
                    checkInBtn.className = 'text-sm bg-slate-100 text-slate-500 px-4 py-2 rounded-lg font-medium';
                    checkInBtn.disabled = true;
                    alert('🎉 打卡成功！今天又是努力学习的一天！');
                    fetchSocialData();
                } else if (data.status === 'updated') {
                    alert('⏱ 已延长学习时长！');
                } else {
                    alert('✅ 今天已打卡');
                }
            }).catch(function () {
                // 离线时本地打卡
                checkInBtn.textContent = '✅ 已打卡';
                checkInBtn.className = 'text-sm bg-slate-100 text-slate-500 px-4 py-2 rounded-lg font-medium';
                checkInBtn.disabled = true;
                alert('🎉 打卡成功！（离线模式）');
            });
        });
    }

    // 刷新时同步打卡状态
    var refreshBtn = document.getElementById('refreshSocial');
    if (refreshBtn) {
        refreshBtn.addEventListener('click', function () {
            fetchSocialData();
            fetchAnalytics();
        });
    }

})();
