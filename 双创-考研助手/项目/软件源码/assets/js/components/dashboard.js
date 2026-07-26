/**
 * 智学伴 · 仪表盘模块
 * 遗忘曲线、分数预测、掌握雷达、学习路径
 */
(function () {
    'use strict';

    window.initDashboard = function () {
        // 先尝试从后端加载
        fetch('http://localhost:8000/api/dashboard').then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data) renderDashboardData(data);
            else renderLocalDashboard();
        }).catch(function () { renderLocalDashboard(); });

        // 加载学习行为分析
        fetch('http://localhost:8000/api/analytics/study-patterns').then(function (r) {
            if (r.ok) return r.json();
            return null;
        }).then(function (data) {
            if (data) renderAnalyticsData(data);
        }).catch(function () {});
    };

    function renderDashboardData(data) {
        document.getElementById('predictedScore').textContent = data.predicted_score || '--';
        document.getElementById('forgettingAlerts').textContent = data.alert_count || '--';
        var mastered = data.mastered_count || 0;
        var total = data.total_knowledge_points || 1;
        document.getElementById('masteredCount').textContent = Math.round(mastered / total * 100) + '%';
        document.getElementById('weakCount').textContent = (data.weak_chapters || []).length;

        // 遗忘曲线
        if (data.forgetting_curve && window.Chart) {
            var fc = data.forgetting_curve;
            new Chart(document.getElementById('forgettingCurveChart'), {
                type: 'line',
                data: {
                    labels: fc.map(function (d) { return '第' + d.day + '天'; }),
                    datasets: [{
                        label: '记忆保持率',
                        data: fc.map(function (d) { return d.retention; }),
                        borderColor: '#6366f1',
                        fill: false,
                        tension: .4,
                        pointBackgroundColor: fc.map(function (d) { return d.is_review_day ? '#f59e0b' : '#6366f1'; }),
                        pointRadius: fc.map(function (d) { return d.is_review_day ? 6 : 3; })
                    }]
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { min: 0, max: 100 } } }
            });
        }

        // 分数预测
        if (data.score_history && data.future_scores && window.Chart) {
            var labels = data.score_history.map(function (s) { return s.week_label; });
            var actualData = data.score_history.map(function (s) { return s.score; });
            var futureLabels = data.future_scores.map(function (f) { return f.label; });
            var allLabels = labels.concat(futureLabels);
            var allActual = actualData.concat(new Array(futureLabels.length).fill(null));
            var allPred = new Array(actualData.length).fill(null).concat(data.future_scores.map(function (f) { return f.pred; }));
            new Chart(document.getElementById('scorePredictionChart'), {
                type: 'line',
                data: {
                    labels: allLabels,
                    datasets: [
                        { label: '实际', data: allActual, borderColor: '#10b981', fill: false, spanGaps: false },
                        { label: '预测', data: allPred, borderColor: '#f59e0b', borderDash: [5, 5], fill: false, pointStyle: 'rectRot' }
                    ]
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { min: 0, max: 100 } } }
            });
        }

        // 掌握雷达
        if (data.mastery && window.Chart) {
            var chapters = Object.keys(data.mastery);
            var scores = chapters.map(function (ch) { return data.mastery[ch]; });
            new Chart(document.getElementById('radarChart'), {
                type: 'radar',
                data: {
                    labels: chapters,
                    datasets: [
                        { label: '当前', data: scores, borderColor: '#6366f1', backgroundColor: 'rgba(99,102,241,.15)' },
                        { label: '目标', data: chapters.map(function () { return 80; }), borderColor: '#94a3b8', borderDash: [4, 4] }
                    ]
                },
                options: { responsive: true, maintainAspectRatio: false, scales: { r: { min: 0, max: 100, ticks: { stepSize: 20 } } } }
            });
        }

        // 学习建议
        var sl = document.getElementById('suggestionList');
        if (sl && data.suggestions) {
            sl.innerHTML = data.suggestions.map(function (s) {
                var colors = { high: 'red', medium: 'amber', low: 'slate' };
                var c = colors[s.priority] || 'slate';
                return '<div class="p-4 bg-' + c + '-50 border rounded-xl">' +
                    '<h4 class="text-sm font-semibold text-' + c + '-800">' + s.icon + ' ' + s.title + '</h4>' +
                    '<p class="text-xs text-' + c + '-600 mt-1">' + s.desc + '</p></div>';
            }).join('');
        }

        // 学习路径
        var lpc = document.getElementById('learningPathContainer');
        if (lpc && data.learning_path) {
            // 如果有 API 返回的学习路径
        } else if (lpc) {
            renderLocalLearningPath();
        }
    };

    function renderAnalyticsData(data) {
        var el = document.getElementById('dashboardAnalytics');
        if (!el) return;

        var mistakeHtml = data.common_mistake_types && data.common_mistake_types.length
            ? data.common_mistake_types.map(function (t) {
                return '<span class="inline-block bg-rose-100 text-rose-700 px-2 py-0.5 rounded-full text-xs">' + t + '</span>';
              }).join(' ')
            : '<span class="text-xs text-slate-400">暂无数据</span>';

        var weakHtml = data.weak_areas && data.weak_areas.length
            ? data.weak_areas.slice(0, 3).map(function (a) {
                return '<span class="inline-block bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full text-xs">' + a + '</span>';
              }).join(' ')
            : '<span class="text-xs text-slate-400">暂无数据</span>';

        var trendIcon = data.score_trend === '上升' ? '📈' : data.score_trend === '波动' ? '📊' : '📋';

        el.innerHTML =
            '<div class="bg-amber-50 rounded-xl border p-4"><p class="text-xs text-amber-500 mb-1">易错类型</p><div class="flex flex-wrap gap-1 mt-2">' + mistakeHtml + '</div></div>' +
            '<div class="bg-rose-50 rounded-xl border p-4"><p class="text-xs text-rose-500 mb-1">薄弱科目</p><div class="flex flex-wrap gap-1 mt-2">' + weakHtml + '</div></div>' +
            '<div class="bg-indigo-50 rounded-xl border p-4"><p class="text-xs text-indigo-500 mb-1">成绩趋势</p><p class="text-2xl font-bold text-indigo-600 mt-1">' + trendIcon + ' ' + data.score_trend + '</p><p class="text-xs text-indigo-400 mt-1">预估 ' + (data.estimated_score_range || '--') + '</p></div>' +
            '<div class="bg-teal-50 rounded-xl border p-4"><p class="text-xs text-teal-500 mb-1">学习效率</p><p class="text-2xl font-bold text-teal-600 mt-1">' + (data.efficiency || '待评估') + '</p><p class="text-xs text-teal-400 mt-1">注意力 ' + (data.attention_decline_after || '约45分钟') + '</p></div>';

        // 如果有学习建议，附加一行
        if (data.suggestion) {
            var suggestionRow = document.createElement('div');
            suggestionRow.className = 'sm:col-span-2 lg:col-span-4 bg-sky-50 rounded-xl border p-3';
            suggestionRow.innerHTML = '<div class="flex items-center gap-2"><span class="text-lg">💡</span><p class="text-sm text-sky-700">' + data.suggestion + '</p></div>';
            el.appendChild(suggestionRow);
        }
    }

    function renderLocalDashboard() {
        // 本地兜底数据
        document.getElementById('predictedScore').textContent = '72';
        document.getElementById('forgettingAlerts').textContent = '2';
        document.getElementById('masteredCount').textContent = '65%';
        document.getElementById('weakCount').textContent = '3';

        try {
            if (window.Chart) {
                new Chart(document.getElementById('forgettingCurveChart'), {
                    type: 'line',
                    data: {
                        labels: Array.from({ length: 31 }, function (_, i) { return '第' + i + '天'; }),
                        datasets: [{
                            label: '记忆保持率',
                            data: Array.from({ length: 31 }, function (_, i) { return Math.round(Math.exp(-i / 7) * 100); }),
                            borderColor: '#6366f1',
                            fill: false,
                            tension: .4
                        }]
                    },
                    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { min: 0, max: 100 } } }
                });
                new Chart(document.getElementById('scorePredictionChart'), {
                    type: 'line',
                    data: {
                        labels: ['第1周', '第4周', '第8周', '第12周', '预测'],
                        datasets: [
                            { label: '实际', data: [52, 58, 65, 72, null], borderColor: '#10b981', fill: false },
                            { label: '预测', data: [null, null, null, 72, 78], borderColor: '#f59e0b', borderDash: [5, 5], fill: false, pointStyle: 'rectRot' }
                        ]
                    },
                    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { min: 0, max: 100 } } }
                });
                new Chart(document.getElementById('radarChart'), {
                    type: 'radar',
                    data: {
                        labels: ['数据结构', '计网', '操作系统', '计组', '高数', '线代', '概率论'],
                        datasets: [
                            { label: '当前', data: [45, 48, 62, 55, 70, 75, 68], borderColor: '#6366f1', backgroundColor: 'rgba(99,102,241,.15)' },
                            { label: '目标', data: [80, 80, 80, 80, 80, 80, 80], borderColor: '#94a3b8', borderDash: [4, 4] }
                        ]
                    },
                    options: { responsive: true, maintainAspectRatio: false, scales: { r: { min: 0, max: 100, ticks: { stepSize: 20 } } } }
                });
            }
        } catch (e) { }

        var sl = document.getElementById('suggestionList');
        if (sl) sl.innerHTML = '<div class="p-4 bg-red-50 border rounded-xl"><h4 class="text-sm font-semibold text-red-800">🔴紧急复习</h4><p class="text-xs text-red-600 mt-1">数据结构掌握度45%，建议安排复习</p></div>' +
            '<div class="p-4 bg-amber-50 border rounded-xl"><h4 class="text-sm font-semibold text-amber-800">🔄间隔复习</h4><p class="text-xs text-amber-600 mt-1">按Ebbinghaus曲线第1、3、7、14天复习</p></div>';

        renderLocalLearningPath();
    }

    function renderLocalLearningPath() {
        var lpc = document.getElementById('learningPathContainer');
        if (!lpc) return;
        var days = [
            { t: '数据结构突破', h: 2.5, w: true },
            { t: '计网突破', h: 2, w: true },
            { t: '操作系统巩固', h: 1.5, w: false },
            { t: '计组巩固', h: 1.5, w: false },
            { t: '高数巩固', h: 1, w: false },
            { t: '线代巩固', h: 1, w: false },
            { t: '模拟测试', h: 2, w: false }
        ];
        lpc.innerHTML = days.map(function (d, i) {
            return '<div class="flex items-start gap-3 pb-4">' +
                '<div class="w-8 h-8 rounded-full ' + (d.w ? 'bg-rose-400' : 'bg-indigo-400') + ' text-white flex items-center justify-center text-xs font-bold shrink-0">' + (i + 1) + '</div>' +
                '<div class="flex-1 bg-slate-50 rounded-xl border p-3">' +
                '<h4 class="text-sm font-semibold">第' + (i + 1) + '天·' + d.t + '</h4>' +
                '<p class="text-xs text-slate-400">⏱' + d.h + 'h</p></div></div>';
        }).join('');
    }

})();
