/* 工业图像异常检测与智能复核系统 V4.0 —— 前端逻辑 */
(function () {
  'use strict';

  // ---------- 状态 ----------
  const state = {
    currentBatch: null,
    currentPage: 'workbench',
    reviewBatchId: null,
    reviewItems: [],
    reviewIndex: -1,
    currentItemId: null,
    currentItem: null,
    showOverlay: true,
    pendingReview: null,
    dirty: false,
    saving: false,
    loading: false,          // 当前项是否正在异步加载（锁定复核操作）
    pollingTimer: null,
    submitting: false,       // 防重复提交（一键体验/批量）
    zoom: 1,
    panX: 0, panY: 0,
    dragging: false,
    dragStartX: 0, dragStartY: 0,
    panStartX: 0, panStartY: 0,
  };

  // ---------- API 封装 ----------
  async function api(path, opts) {
    const res = await fetch(path, opts);
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) return res.json();
    return res;
  }
  function jsonOpt(method, body) {
    return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  }

  // ---------- 页面切换 ----------
  function switchPage(page) {
    if (state.currentPage === 'review' && page !== 'review' && state.dirty) {
      if (!confirm('当前有未保存的复核改动，确定离开？')) return;
    }
    state.currentPage = page;
    document.querySelectorAll('.nav-item, .nav-sub').forEach(n => n.classList.toggle('active', n.dataset.page === page));
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.getElementById('page-' + page).classList.add('active');
    const titles = { workbench: '检测工作台', review: '结果复核', history: '批次与历史', experiment: '模型与实验', model: '运行状态', help: '使用说明' };
    document.getElementById('page-title').textContent = titles[page] || '';
    if (page === 'workbench') { refreshHomeDashboard(); }
    if (page === 'history') loadHistory();
    if (page === 'model') loadModelStatus();
    if (page === 'experiment') loadExperiment();
    if (page === 'review') refreshModelChip();
  }
  document.querySelectorAll('.nav-item, .nav-sub').forEach(n => n.addEventListener('click', () => switchPage(n.dataset.page)));

  // ---------- 模型状态（顶栏）----------
  const STATE_TEXT = { idle: '模型未加载', loading: '模型加载中…', ready: '模型已就绪', error: '模型加载失败', disconnected: '服务已断开' };
  async function refreshModelChip() {
    try {
      const data = await api('/api/model');
      const st = data.model.state;
      const chip = document.getElementById('model-chip');
      chip.className = 'model-chip state-' + st;
      if (st === 'ready') document.getElementById('model-chip-text').textContent = data.product.product_name + '（已就绪）';
      else document.getElementById('model-chip-text').textContent = STATE_TEXT[st] || st;
      document.getElementById('device-chip').textContent = '设备：' + (data.model.device || '—');
    } catch (e) {
      document.getElementById('model-chip').className = 'model-chip state-disconnected';
      document.getElementById('model-chip-text').textContent = STATE_TEXT.disconnected;
      document.getElementById('device-chip').textContent = '设备：—';
    }
  }

  // ---------- 首页：统计 + 最近批次 ----------
  async function refreshHomeDashboard() {
    try {
      const data = await api('/api/batches');
      const batches = (data && data.batches) || [];
      const stats = { total: 0, done: 0, failed: 0, pending: 0, abnormal: 0 };
      for (const b of batches) {
        const d = await api('/api/batches/' + b.id);
        if (!d || !d.items) continue;
        stats.total += d.count || 0;
        stats.done += (d.by_status && d.by_status.done) || 0;
        stats.failed += (d.by_status && d.by_status.failed) || 0;
        stats.pending += (d.by_review && d.by_review.pending) || 0;
        stats.abnormal += (d.by_review && d.by_review.abnormal) || 0;
      }
      renderStatCards(document.getElementById('home-stats-row'), stats);

      const listEl = document.getElementById('recent-batch-list');
      listEl.innerHTML = '';
      if (!batches.length) {
        listEl.innerHTML = '<div class="recent-batch-empty">暂无批次，请先新建批次并检测</div>';
      } else {
        for (const b of batches.slice(0, 5)) {
          const d = await api('/api/batches/' + b.id);
          const done = (d && d.by_status && d.by_status.done) || 0;
          const pending = (d && d.by_review && d.by_review.pending) || 0;
          const abnormal = (d && d.by_review && d.by_review.abnormal) || 0;
          const item = document.createElement('div');
          item.className = 'recent-batch-item';
          const no = document.createElement('div');
          no.className = 'recent-batch-no';
          no.textContent = b.batch_no;
          const meta = document.createElement('div');
          meta.className = 'recent-batch-meta';
          meta.textContent = `已完成 ${done} 张 · 待复核 ${pending} 张 · 异常 ${abnormal} 张`;
          const badge = document.createElement('span');
          badge.className = 'recent-batch-badge';
          badge.textContent = b.status === 'completed' ? '已完成' : '进行中';
          const btn = document.createElement('button');
          btn.className = 'btn btn-sm';
          btn.textContent = '进入';
          btn.addEventListener('click', () => enterReview(b.id));
          item.appendChild(no); item.appendChild(meta); item.appendChild(badge); item.appendChild(btn);
          listEl.appendChild(item);
        }
      }
    } catch (e) { /* ignore */ }
  }

  function renderStatCards(container, stats) {
    container.innerHTML = '';
    const defs = [
      ['total', '图片总数', stats.total],
      ['ok', '检测完成', stats.done],
      ['fail', '检测失败', stats.failed],
      ['pending', '待复核', stats.pending],
      ['abnormal', '人工判异常', stats.abnormal],
    ];
    defs.forEach(([key, label, num]) => {
      const card = document.createElement('div');
      card.className = 'stat-card stat-' + key;
      const n = document.createElement('div'); n.className = 'stat-num'; n.textContent = num;
      const l = document.createElement('div'); l.className = 'stat-label'; l.textContent = label;
      card.appendChild(n); card.appendChild(l);
      container.appendChild(card);
    });
  }

  document.getElementById('btn-goto-history').addEventListener('click', () => switchPage('history'));

  // ---------- 工作台 ----------
  async function loadProductInfo() {
    try {
      const data = await api('/api/model');
      document.getElementById('product-fixed').textContent = data.product.product_name + ' · ' + data.product.view + '（固定视角）';
    } catch (e) { /* ignore */ }
  }
  function renderQueue() {
    const bid = state.currentBatch && state.currentBatch.id;
    if (!bid) { document.getElementById('queue-list').innerHTML = ''; return; }
    loadBatchQueue(bid);
  }
  async function loadBatchQueue(bid) {
    const data = await api('/api/batches/' + bid);
    if (!data || !data.items) return;
    state.currentBatch = data;
    const list = document.getElementById('queue-list');
    list.innerHTML = '';
    const items = [...data.items].sort((a, b) => {
      const sa = a.status === 'done' ? 1 : 0;
      const sb = b.status === 'done' ? 1 : 0;
      if (sa !== sb) return sa - sb;
      return a.created_at.localeCompare(b.created_at);
    });
    items.forEach(it => {
      const div = document.createElement('div');
      div.className = 'queue-item';
      const thumb = document.createElement('img');
      thumb.className = 'queue-thumb';
      thumb.src = '/api/items/' + it.id + '/image';
      thumb.alt = '';
      const info = document.createElement('div');
      info.className = 'queue-info';
      const name = document.createElement('div');
      name.className = 'queue-name';
      name.textContent = it.filename || it.work_no || it.id;
      const sub = document.createElement('div');
      sub.className = 'queue-sub';
      sub.textContent = (it.work_no ? '工件 ' + it.work_no + ' · ' : '') + statusText(it.status);
      info.appendChild(name); info.appendChild(sub);
      const score = document.createElement('div');
      score.className = 'queue-score';
      if (it.status === 'done') score.textContent = 'ICLRA ' + (it.iclra_score != null ? it.iclra_score.toFixed(5) : '—');
      else if (it.status === 'failed') { score.textContent = it.error || '失败'; score.style.color = 'var(--danger)'; }
      const status = document.createElement('div');
      status.className = 'queue-status st-' + it.status;
      status.textContent = statusText(it.status);
      div.appendChild(thumb); div.appendChild(info); div.appendChild(score); div.appendChild(status);
      list.appendChild(div);
    });
  }
  function statusText(s) {
    const m = { queued: '排队中', running: '检测中', done: '已完成', failed: '失败', cancelled: '已取消' };
    return m[s] || s;
  }
  document.getElementById('btn-create-batch').addEventListener('click', async () => {
    const no = document.getElementById('batch-no').value.trim() || autoBatchNo();
    const batch = await api('/api/batches', jsonOpt('POST', { batch_no: no }));
    if (batch.error) { alert(batch.error); return; }
    state.currentBatch = batch;
    document.getElementById('batch-no').value = '';
    renderQueue();
  });
  document.getElementById('btn-load-samples').addEventListener('click', async () => {
    const no = 'SAMPLE-' + Date.now().toString().slice(-6);
    const batch = await api('/api/batches', jsonOpt('POST', { batch_no: no, is_sample: true }));
    if (batch.error) { alert(batch.error); return; }
    state.currentBatch = batch;
    await uploadSampleImages(batch.id);
    renderQueue();
  });

  // 自动生成批次号
  function autoBatchNo() {
    const d = new Date();
    const pad = n => String(n).padStart(2, '0');
    return 'B' + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds());
  }

  // 上传示例图片（从原工程只读读取 samples/test）
  async function uploadSampleImages(bid, names) {
    const sampleNames = names || [
      '001_A120_I01.png','002_A120_I01.png','005_A120_I01.png','006_A120_I01.png',
      '007_A120_I01.png','scratch_1_000_A120_I01.png','scratch_1_001_A120_I02.png',
      'scratch_1_002_A120_I01.png','hole_1_007_A120_I02.png','damage_1_008_A120_I01.png',
    ];
    const fd = new FormData();
    for (const n of sampleNames) {
      const p = await fetch('/api/samples/' + n);
      if (!p.ok) continue;
      const blob = await p.blob();
      fd.append('files', new File([blob], n, { type: 'image/png' }));
    }
    const res = await api('/api/batches/' + bid + '/images', { method: 'POST', body: fd });
    if (res.error) { alert(res.error); return false; }
    return true;
  }

  // 通用：建批 + 上传 + 运行 + 轮询（返回 batch）
  async function createAndRun(sampleNames, opts) {
    if (state.submitting) return null;
    state.submitting = true;
    disableQuickActions(true);
    try {
      const is_sample = !!(opts && opts.is_sample);
      const no = (opts && opts.batch_no) || (is_sample ? 'SAMPLE-' + Date.now().toString().slice(-6) : autoBatchNo());
      const batch = await api('/api/batches', jsonOpt('POST', { batch_no: no, is_sample: is_sample }));
      if (batch.error) { alert(batch.error); return null; }
      state.currentBatch = batch;
      // is_sample（批量）：上传默认 10 张示例；单图：上传指定名称
      if (is_sample) {
        await uploadSampleImages(batch.id, null);
      } else if (sampleNames && sampleNames.length) {
        await uploadSampleImages(batch.id, sampleNames);
      }
      const res = await api('/api/batches/' + batch.id + '/run', jsonOpt('POST', {}));
      if (res.error) { alert(res.error); return batch; }
      renderQueue();
      startPolling(batch.id, () => { enterReview(batch.id); });
      return batch;
    } finally {
      state.submitting = false;
      disableQuickActions(false);
    }
  }

  function disableQuickActions(disabled) {
    ['qa-single', 'qa-batch', 'qa-upload'].forEach(id => {
      document.getElementById(id).classList.toggle('disabled', disabled);
    });
  }

  // 一键体验：单张孔洞示例
  document.getElementById('qa-single-btn').addEventListener('click', () => {
    createAndRun(['hole_1_007_A120_I02.png'], {});
  });
  document.getElementById('qa-single').addEventListener('click', (e) => {
    if (e.target.closest('#qa-single-btn')) return;
    createAndRun(['hole_1_007_A120_I02.png'], {});
  });

  // 一键批量：10 张示例
  document.getElementById('qa-batch-btn').addEventListener('click', () => {
    createAndRun(null, { is_sample: true });
  });
  document.getElementById('qa-batch').addEventListener('click', (e) => {
    if (e.target.closest('#qa-batch-btn')) return;
    createAndRun(null, { is_sample: true });
  });

  // 一键上传：触发文件选择
  document.getElementById('qa-upload-btn').addEventListener('click', () => fileInput.click());
  document.getElementById('qa-upload').addEventListener('click', (e) => {
    if (e.target.closest('#qa-upload-btn')) return;
    fileInput.click();
  });
  const dropzone = document.getElementById('dropzone');
  const fileInput = document.getElementById('file-input');
  dropzone.addEventListener('click', () => fileInput.click());
  dropzone.addEventListener('dragover', e => { e.preventDefault(); dropzone.classList.add('dragover'); });
  dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
  dropzone.addEventListener('drop', e => { e.preventDefault(); dropzone.classList.remove('dragover'); handleFiles(e.dataTransfer.files); });
  fileInput.addEventListener('change', () => {
    const snapshot = Array.from(fileInput.files);
    fileInput.value = '';
    handleFiles(snapshot);
  });
  function handleFiles(files) {
    if (!files || !files.length) return;
    if (!state.currentBatch) {
      // 未建批：自动建批后上传
      autoCreateAndUpload(files);
      return;
    }
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    // 附加工件号（若填写）
    const wn = document.getElementById('work-no').value.trim();
    if (wn) {
      for (let i = 0; i < files.length; i++) {
        fd.append('work_nos', files.length === 1 ? wn : wn + '-' + String(i + 1).padStart(3, '0'));
      }
    }
    api('/api/batches/' + state.currentBatch.id + '/images', { method: 'POST', body: fd })
      .then(res => { if (res.error) alert(res.error); renderQueue(); });
  }

  // 未建批时自动建批并上传
  async function autoCreateAndUpload(files) {
    if (state.submitting) return;
    state.submitting = true;
    disableQuickActions(true);
    try {
      const no = document.getElementById('batch-no').value.trim() || autoBatchNo();
      const batch = await api('/api/batches', jsonOpt('POST', { batch_no: no }));
      if (batch.error) { alert(batch.error); return; }
      state.currentBatch = batch;
      document.getElementById('batch-no').value = '';
      const fd = new FormData();
      for (const f of files) fd.append('files', f);
      const wn = document.getElementById('work-no').value.trim();
      if (wn) {
        for (let i = 0; i < files.length; i++) {
          fd.append('work_nos', files.length === 1 ? wn : wn + '-' + String(i + 1).padStart(3, '0'));
        }
      }
      const res = await api('/api/batches/' + batch.id + '/images', { method: 'POST', body: fd });
      if (res.error) { alert(res.error); return; }
      renderQueue();
    } finally {
      state.submitting = false;
      disableQuickActions(false);
    }
  }
  document.getElementById('btn-start-detect').addEventListener('click', async () => {
    if (!state.currentBatch) { alert('请先新建批次或上传图片'); return; }
    const res = await api('/api/batches/' + state.currentBatch.id + '/run', jsonOpt('POST', {}));
    if (res.error) { alert(res.error); return; }
    renderQueue();
    startPolling(state.currentBatch.id, () => { enterReview(state.currentBatch.id); });
  });
  document.getElementById('btn-cancel').addEventListener('click', async () => {
    if (!state.currentBatch) { alert('请先新建批次'); return; }
    await api('/api/batches/' + state.currentBatch.id + '/cancel', jsonOpt('POST', {}));
    renderQueue();
  });
  function startPolling(bid, onComplete) {
    if (state.pollingTimer) clearInterval(state.pollingTimer);
    const progress = document.getElementById('detect-progress');
    progress.hidden = false;
    state.pollingTimer = setInterval(async () => {
      const data = await api('/api/batches/' + bid);
      if (!data || !data.items) return;
      state.currentBatch = data;
      if (state.currentPage === 'workbench') loadBatchQueue(bid);
      const total = data.items.length;
      const done = (data.by_status && data.by_status.done) || 0;
      const failed = (data.by_status && data.by_status.failed) || 0;
      const active = data.items.some(it => it.status === 'running' || it.status === 'queued');
      // 进度条
      const pct = total ? Math.round((done + failed) / total * 100) : 0;
      document.getElementById('detect-progress-fill').style.width = pct + '%';
      document.getElementById('detect-progress-text').textContent =
        `检测中… 已完成 ${done} 张，失败 ${failed} 张，共 ${total} 张`;
      if (!active) {
        clearInterval(state.pollingTimer);
        state.pollingTimer = null;
        progress.hidden = true;
        refreshModelChip();
        refreshHomeDashboard();
        renderQueue();
        if (onComplete) onComplete();
      }
    }, 800);
  }

  // ---------- 复核 ----------
  function confirmLeaveReview() {
    if (state.dirty) return confirm('当前有未保存的复核改动，确定放弃并切换？');
    return true;
  }
  async function enterReview(bid) {
    if (!confirmLeaveReview()) return;
    state.reviewBatchId = bid;
    state.currentItemId = null;
    state.currentItem = null;
    state.pendingReview = null;
    state.dirty = false;
    state.loading = false;
    await loadReview(bid);
    switchPage('review');
  }
  async function loadReview(bid) {
    const data = await api('/api/batches/' + bid);
    if (!data || !data.items) return;
    document.getElementById('review-batch-title').textContent = '批次 ' + data.batch_no;
    applyReviewFilter(data.items);
  }

  function applyReviewFilter(items) {
    const fs = document.getElementById('filter-status').value;
    const sort = document.getElementById('filter-sort').value;
    let list = items.filter(it => {
      if (it.status !== 'done') return false;
      if (fs !== 'all' && it.review_status !== fs) return false;
      return true;
    });
    if (sort === 'score_desc') list.sort((a, b) => (b.iclra_score || 0) - (a.iclra_score || 0));
    else if (sort === 'score_asc') list.sort((a, b) => (a.iclra_score || 0) - (b.iclra_score || 0));
    else list.sort((a, b) => (a.filename || '').localeCompare(b.filename || ''));
    state.reviewItems = list;
    renderReviewList();
    const pendingIdx = list.findIndex(it => it.review_status === 'pending');
    const targetIdx = pendingIdx >= 0 ? pendingIdx : (list.length ? 0 : -1);
    if (targetIdx >= 0) selectReviewItem(targetIdx, true);
    else showReviewEmpty();
  }

  function showReviewEmpty() {
    state.reviewIndex = -1;
    state.currentItemId = null;
    state.currentItem = null;
    state.pendingReview = null;
    state.dirty = false;
    state.loading = false;
    document.getElementById('review-empty').hidden = false;
    document.getElementById('review-viewer').hidden = true;
  }

  function renderReviewList() {
    const list = document.getElementById('review-list');
    list.innerHTML = '';
    const statusMap = { normal: '正常', abnormal: '异常', pending: '待复核', reshoot: '待复拍' };
    state.reviewItems.forEach((it, idx) => {
      const div = document.createElement('div');
      div.className = 'review-item' + (idx === state.reviewIndex ? ' selected' : '');
      const name = document.createElement('div');
      name.className = 'review-item-name';
      name.textContent = it.filename || it.work_no || it.id;
      const sub = document.createElement('div');
      sub.className = 'review-item-sub';
      const score = document.createElement('div');
      score.className = 'review-item-score';
      score.textContent = 'ICLRA ' + (it.iclra_score != null ? it.iclra_score.toFixed(5) : '—');
      const st = document.createElement('div');
      st.className = 'review-item-status rs-' + it.review_status;
      st.textContent = statusMap[it.review_status] || it.review_status;
      sub.appendChild(score); sub.appendChild(st);
      div.appendChild(name); div.appendChild(sub);
      div.addEventListener('click', () => selectReviewItem(idx));
      list.appendChild(div);
    });
    // 更新侧栏计数
    const pending = state.reviewItems.filter(it => it.review_status === 'pending').length;
    document.getElementById('review-count').textContent =
      '共 ' + state.reviewItems.length + ' 张 · 待复核 ' + pending + ' 张';
  }

  // 计算当前项在批次内按 ICLRA 降序的排名
  function computeRank(iid) {
    if (!state.currentBatch || !state.currentBatch.items) return '—';
    const scored = state.currentBatch.items
      .filter(it => it.status === 'done' && it.iclra_score != null)
      .sort((a, b) => b.iclra_score - a.iclra_score);
    const idx = scored.findIndex(it => it.id === iid);
    return idx >= 0 ? (idx + 1) + ' / ' + scored.length : '—';
  }

  function selectReviewItem(idx, force) {
    if (!force && state.dirty && state.currentItemId &&
        state.reviewItems[idx] && state.reviewItems[idx].id !== state.currentItemId) {
      if (!confirm('当前有未保存的复核改动，确定切换？')) return;
    }
    state.reviewIndex = idx;
    const it = state.reviewItems[idx];
    if (!it) return;
    state.currentItemId = it.id;
    state.currentItem = it;
    state.pendingReview = null;
    state.dirty = false;
    document.getElementById('save-hint').textContent = '';
    renderReviewList();
    document.getElementById('review-empty').hidden = true;
    document.getElementById('review-viewer').hidden = false;
    loadReviewItem(it.id);
  }

  function setReviewControlsLocked(locked) {
    document.querySelectorAll('.review-buttons .btn').forEach(b => b.disabled = locked);
    document.getElementById('btn-save-next').disabled = locked || state.saving;
    document.getElementById('review-note').disabled = locked;
    document.getElementById('btn-prev').disabled = locked;
    document.getElementById('btn-next').disabled = locked;
    document.getElementById('btn-skip').disabled = locked;
  }

  async function loadReviewItem(iid) {
    // 进入加载状态：清空旧画面、锁定复核，防止误提交
    state.loading = true;
    setReviewControlsLocked(true);
    document.getElementById('viewer-img').src = '';
    document.getElementById('viewer-overlay-img').src = '';
    document.getElementById('f0-overlay-img').src = '';
    document.getElementById('peak-marker').hidden = true;
    document.getElementById('colorbar').hidden = true;
    ['meta-work-no','meta-detect-status','meta-f0','meta-iclra','meta-time','meta-peak'].forEach(id => {
      document.getElementById(id).textContent = '—';
    });
    document.getElementById('meta-peak-detail').textContent = '—';
    document.getElementById('save-hint').textContent = '加载中…';

    let it = null;
    try { it = await api('/api/items/' + iid); } catch (e) { it = null; }
    // 丢弃过期响应：若期间已切图，不更新画面
    if (iid !== state.currentItemId) return;

    if (!it || it.error) {
      state.loading = false;
      document.getElementById('save-hint').textContent = '加载失败，请点击重试';
      const btnSave = document.getElementById('btn-save-next');
      btnSave.disabled = true;
      btnSave.textContent = '重试';
      btnSave.onclick = () => loadReviewItem(iid);
      return;
    }

    state.currentItem = it;
    // 注意：图片尚未加载完成，state.loading 保持 true，直到下方图片就绪。
    const btnSave = document.getElementById('btn-save-next');
    btnSave.textContent = '保存并下一张';
    btnSave.onclick = null;

    const t = Date.now();
    const viewerImg = document.getElementById('viewer-img');
    const overlayImg = document.getElementById('viewer-overlay-img');
    const f0Img = document.getElementById('f0-overlay-img');
    const imgSrc = '/api/items/' + iid + '/image?t=' + t;
    const overlaySrc = '/api/items/' + iid + '/overlay?method=ICLRA&t=' + t;
    const f0Src = '/api/items/' + iid + '/overlay?method=F0&t=' + t;

    // 元数据先填充（不含图片状态）
    document.getElementById('meta-work-no').textContent = it.work_no || '—';
    document.getElementById('meta-filename').textContent = it.filename || '—';
    document.getElementById('meta-detect-status').textContent = statusText(it.status);
    document.getElementById('meta-f0').textContent = it.f0_score != null ? it.f0_score.toFixed(5) : '—';
    document.getElementById('meta-iclra').textContent = it.iclra_score != null ? it.iclra_score.toFixed(5) : '—';
    document.getElementById('meta-rank').textContent = computeRank(iid);
    document.getElementById('meta-time').textContent = it.total_ms != null ? it.total_ms.toFixed(1) + ' ms' : '—';
    document.getElementById('review-note').value = it.review_note || '';
    document.getElementById('f0-score-value').textContent = it.f0_score != null ? it.f0_score.toFixed(5) : '—';

    const om = it.overlay_meta;
    if (om && om.peak_iclra) {
      const [r, c] = om.peak_iclra;
      document.getElementById('meta-peak').textContent = '第 ' + (r + 1) + ' 行 第 ' + (c + 1) + ' 列';
      document.getElementById('meta-peak-detail').textContent = '内部索引 (行 ' + r + ', 列 ' + c + ') · 32×32 网格';
      renderPeakMarker(om.peak_iclra, om.grid_size);
      renderColorbar(om.vmax);
    } else if (it.grids && it.grids.ICLRA) {
      const g = it.grids.ICLRA;
      let maxV = -1, mi = 0, mj = 0;
      for (let i = 0; i < 32; i++) for (let j = 0; j < 32; j++) {
        if (g[i][j] > maxV) { maxV = g[i][j]; mi = i; mj = j; }
      }
      document.getElementById('meta-peak').textContent = '第 ' + (mi + 1) + ' 行 第 ' + (mj + 1) + ' 列';
      document.getElementById('meta-peak-detail').textContent = '内部索引 (行 ' + mi + ', 列 ' + mj + ')';
      renderPeakMarker([mi, mj], 32);
      renderColorbar(maxV);
    } else {
      document.getElementById('peak-marker').hidden = true;
      document.getElementById('colorbar').hidden = true;
    }

    highlightReviewBtns(it.review_status);
    resetZoom();
    applyOpacity();
    applyBrighten();
    applyOverlayToggle();

    // 图片加载完成后再清除「加载中」并解锁；期间保持锁定，防止误提交。
    // 两张关键图（原图 + ICLRA 叠加图）都加载成功且 ID 仍一致才解锁。
    const imgOk = await waitImagesLoaded([viewerImg, overlayImg], [imgSrc, overlaySrc], iid);
    f0Img.src = f0Src;

    // 若加载期间已切到别的项，放弃本次解锁
    if (iid !== state.currentItemId) return;

    state.loading = false;
    if (!imgOk) {
      // 原图或叠加图加载失败（如 404），仍展示已填充的元数据，但提示加载异常并保持可重试
      document.getElementById('save-hint').textContent = '图片加载失败，请点击重试';
      const btnSaveRetry = document.getElementById('btn-save-next');
      btnSaveRetry.disabled = false;
      btnSaveRetry.textContent = '重试';
      btnSaveRetry.onclick = () => loadReviewItem(iid);
      document.getElementById('review-note').disabled = false;
      document.querySelectorAll('.review-buttons .btn').forEach(b => b.disabled = false);
      updateNavButtons();
      return;
    }

    document.getElementById('save-hint').textContent = '';
    document.querySelectorAll('.review-buttons .btn').forEach(b => b.disabled = false);
    document.getElementById('review-note').disabled = false;
    document.getElementById('btn-save-next').disabled = state.saving;
    updateNavButtons();
  }

  // 等待若干 <img> 加载完成（load 或 error 都算结束）；全部结束且 ID 未变时 resolve。
  // 返回 true 表示成功（无 error），false 表示有图失败（如 404）。
  function waitImagesLoaded(imgs, srcs, iid) {
    return new Promise(resolve => {
      let pending = imgs.length;
      let failed = false;
      if (!pending) { resolve(true); return; }
      const done = (isError) => {
        if (isError) failed = true;
        pending -= 1;
        if (pending <= 0) resolve(!failed);
      };
      imgs.forEach((img, i) => {
        const onLoad = () => { img.removeEventListener('load', onLoad); img.removeEventListener('error', onErr); done(false); };
        const onErr = () => { img.removeEventListener('load', onLoad); img.removeEventListener('error', onErr); done(true); };
        img.addEventListener('load', onLoad);
        img.addEventListener('error', onErr);
        img.src = srcs[i];
      });
    });
  }

  function renderPeakMarker(peak, gridSize) {
    const marker = document.getElementById('peak-marker');
    if (!peak) { marker.hidden = true; return; }
    const [r, c] = peak;
    marker.hidden = false;
    const cell = 448 / gridSize;
    const offX = (c + 0.5) * cell - 224;
    const offY = (r + 0.5) * cell - 224;
    const size = cell;
    marker.style.left = '50%';
    marker.style.top = '50%';
    marker.style.width = '0px';
    marker.style.height = '0px';
    marker.style.transform = 'translate(' + offX + 'px,' + offY + 'px) scale(' + state.zoom + ')';
    const box = marker.querySelector('.peak-box');
    box.style.width = size + 'px';
    box.style.height = size + 'px';
    box.style.left = '0px';
    box.style.top = '0px';
    const crossLen = size * 0.8;
    const ch = marker.querySelector('.peak-cross-h');
    ch.style.width = (size + crossLen) + 'px';
    ch.style.left = (-crossLen / 2) + 'px';
    ch.style.top = '-1px';
    const cv = marker.querySelector('.peak-cross-v');
    cv.style.height = (size + crossLen) + 'px';
    cv.style.top = (-crossLen / 2) + 'px';
    cv.style.left = '-1px';
  }

  function renderColorbar(vmax) {
    const cb = document.getElementById('colorbar');
    if (vmax == null) { cb.hidden = true; return; }
    cb.hidden = false;
    document.getElementById('colorbar-max').textContent = vmax.toFixed(4);
  }

  function highlightReviewBtns(status) {
    document.querySelectorAll('.review-buttons .btn').forEach(b => {
      b.classList.toggle('active', b.dataset.review === status);
    });
  }
  function updateNavButtons() {
    document.getElementById('btn-prev').disabled = state.reviewIndex <= 0 || state.loading;
    document.getElementById('btn-next').disabled = state.reviewIndex >= state.reviewItems.length - 1 || state.loading;
    document.getElementById('btn-skip').disabled = state.loading;
    document.getElementById('btn-save-next').disabled = state.saving || state.loading;
  }

  document.getElementById('filter-status').addEventListener('change', () => {
    if (confirmLeaveReview()) {
      state.pendingReview = null; state.dirty = false;
      if (state.reviewBatchId) loadReview(state.reviewBatchId);
    }
  });
  document.getElementById('filter-sort').addEventListener('change', () => {
    if (confirmLeaveReview()) {
      state.pendingReview = null; state.dirty = false;
      if (state.reviewBatchId) loadReview(state.reviewBatchId);
    }
  });

  document.getElementById('btn-prev').addEventListener('click', () => {
    if (state.reviewIndex > 0) selectReviewItem(state.reviewIndex - 1);
  });
  document.getElementById('btn-next').addEventListener('click', () => {
    if (state.reviewIndex < state.reviewItems.length - 1) selectReviewItem(state.reviewIndex + 1);
  });
  document.getElementById('btn-skip').addEventListener('click', () => {
    if (state.reviewIndex < state.reviewItems.length - 1) selectReviewItem(state.reviewIndex + 1);
  });

  document.querySelectorAll('.review-buttons .btn').forEach(b => {
    b.addEventListener('click', () => {
      if (!state.currentItemId || state.loading) return;
      state.pendingReview = b.dataset.review;
      state.dirty = true;
      highlightReviewBtns(b.dataset.review);
    });
  });
  document.getElementById('review-note').addEventListener('input', () => { state.dirty = true; });

  document.getElementById('btn-save-next').addEventListener('click', async () => {
    if (!state.currentItemId) return;
    if (state.saving || state.loading) return;
    const status = state.pendingReview || state.currentItem.review_status || 'pending';
    const note = document.getElementById('review-note').value.trim();
    const savingItemId = state.currentItemId;
    state.saving = true;
    setReviewControlsLocked(true);
    const saveHint = document.getElementById('save-hint');
    saveHint.textContent = '保存中…';
    try {
      const res = await api('/api/items/' + savingItemId + '/review', jsonOpt('POST', { review_status: status, note: note }));
      if (res.error) {
        saveHint.textContent = '保存失败：' + res.error + '（已保留当前项）';
        state.saving = false;
        setReviewControlsLocked(false);
        return;
      }
      const idx = state.reviewItems.findIndex(x => x.id === savingItemId);
      if (idx >= 0) {
        state.reviewItems[idx].review_status = status;
        state.reviewItems[idx].review_note = note;
      }
      state.pendingReview = null;
      state.dirty = false;
      state.saving = false;
      saveHint.textContent = '已保存';
      await reloadReviewAfterSave();
    } catch (e) {
      saveHint.textContent = '保存失败（网络错误），已保留当前项';
      state.saving = false;
      setReviewControlsLocked(false);
    }
  });

  // 保存成功后：重新拉取批次，按当前筛选排序重算列表，选中下一项
  async function reloadReviewAfterSave() {
    const fs = document.getElementById('filter-status').value;
    const sort = document.getElementById('filter-sort').value;
    const data = await api('/api/batches/' + state.reviewBatchId);
    if (!data || !data.items) return;
    let list = data.items.filter(it => it.status === 'done' && (fs === 'all' || it.review_status === fs));
    if (sort === 'score_desc') list.sort((a, b) => (b.iclra_score || 0) - (a.iclra_score || 0));
    else if (sort === 'score_asc') list.sort((a, b) => (a.iclra_score || 0) - (b.iclra_score || 0));
    else list.sort((a, b) => (a.filename || '').localeCompare(b.filename || ''));
    state.reviewItems = list;
    // 选中「当前项之后」的下一项（按新列表），优先选当前项的下一位置
    const curIdx = list.findIndex(x => x.id === state.currentItemId);
    let targetIdx = -1;
    if (curIdx >= 0 && curIdx + 1 < list.length) targetIdx = curIdx + 1;
    else {
      // 当前项已不在列表（如被 pending 筛选过滤），选首个待复核项
      const pendingIdx = list.findIndex(it => it.review_status === 'pending');
      targetIdx = pendingIdx >= 0 ? pendingIdx : (list.length ? 0 : -1);
    }
    renderReviewList();
    if (targetIdx >= 0) selectReviewItem(targetIdx, true);
    else showReviewEmpty();
  }

  document.getElementById('opacity-slider').addEventListener('input', applyOpacity);
  function applyOpacity() {
    const v = document.getElementById('opacity-slider').value / 100;
    document.getElementById('viewer-overlay-img').style.opacity = v;
  }
  document.getElementById('btn-brighten').addEventListener('change', applyBrighten);
  function applyBrighten() {
    const on = document.getElementById('btn-brighten').checked;
    document.getElementById('viewer-img').style.filter = on ? 'brightness(1.6)' : 'none';
  }
  document.getElementById('btn-toggle-original').addEventListener('click', () => {
    state.showOverlay = !state.showOverlay;
    applyOverlayToggle();
  });
  function applyOverlayToggle() {
    const overlay = document.getElementById('viewer-overlay-img');
    overlay.hidden = !state.showOverlay;
    document.getElementById('btn-toggle-original').textContent = state.showOverlay ? '隐藏叠加' : '显示叠加';
  }

  // ---------- 图片缩放与拖拽 ----------
  function resetZoom() {
    state.zoom = 1;
    state.panX = 0; state.panY = 0;
    applyTransform();
    document.getElementById('zoom-level').textContent = '100%';
  }
  function applyTransform() {
    const tx = 'translate(-50%, -50%) translate(' + state.panX + 'px,' + state.panY + 'px) scale(' + state.zoom + ')';
    document.getElementById('viewer-img').style.transform = tx;
    document.getElementById('viewer-overlay-img').style.transform = tx;
    const om = state.currentItem && state.currentItem.overlay_meta;
    if (om && om.peak_iclra && !document.getElementById('peak-marker').hidden) {
      renderPeakMarker(om.peak_iclra, om.grid_size);
    }
  }
  function zoomBy(factor) {
    let nz = state.zoom * factor;
    nz = Math.max(0.5, Math.min(6, nz));
    state.zoom = nz;
    applyTransform();
    document.getElementById('zoom-level').textContent = Math.round(nz * 100) + '%';
  }
  document.getElementById('btn-zoom-in').addEventListener('click', () => zoomBy(1.25));
  document.getElementById('btn-zoom-out').addEventListener('click', () => zoomBy(0.8));
  document.getElementById('btn-zoom-fit').addEventListener('click', resetZoom);
  document.getElementById('viewer-canvas').addEventListener('wheel', (e) => {
    e.preventDefault();
    zoomBy(e.deltaY < 0 ? 1.15 : 0.87);
  }, { passive: false });
  const canvas = document.getElementById('viewer-canvas');
  canvas.addEventListener('mousedown', (e) => {
    state.dragging = true;
    state.dragStartX = e.clientX;
    state.dragStartY = e.clientY;
    state.panStartX = state.panX;
    state.panStartY = state.panY;
    canvas.classList.add('dragging');
    e.preventDefault();
  });
  window.addEventListener('mousemove', (e) => {
    if (!state.dragging) return;
    state.panX = state.panStartX + (e.clientX - state.dragStartX);
    state.panY = state.panStartY + (e.clientY - state.dragStartY);
    applyTransform();
  });
  window.addEventListener('mouseup', () => {
    if (state.dragging) { state.dragging = false; canvas.classList.remove('dragging'); }
  });

  document.getElementById('btn-back-workbench').addEventListener('click', () => switchPage('workbench'));

  // 复核页导出
  document.getElementById('btn-export-csv').addEventListener('click', () => {
    if (state.reviewBatchId) window.open('/api/batches/' + state.reviewBatchId + '/export?format=csv');
  });
  document.getElementById('btn-export-json').addEventListener('click', () => {
    if (state.reviewBatchId) window.open('/api/batches/' + state.reviewBatchId + '/export?format=json');
  });

  // ---------- 历史 ----------
  async function loadHistory() {
    const data = await api('/api/batches');
    if (!data || !data.batches) return;
    const q = document.getElementById('history-search').value.trim().toLowerCase();
    let batches = data.batches;
    if (q) batches = batches.filter(b => (b.batch_no || '').toLowerCase().includes(q));
    const stats = { total: 0, ok: 0, fail: 0, pending: 0, abnormal: 0 };
    const tbody = document.getElementById('history-tbody');
    tbody.innerHTML = '';
    for (const b of batches) {
      const detail = await api('/api/batches/' + b.id);
      if (!detail || !detail.items) continue;
      const byStatus = detail.by_status || {};
      const byReview = detail.by_review || {};
      const cnt = detail.count || 0;
      stats.total += cnt;
      stats.ok += byStatus.done || 0;
      stats.fail += byStatus.failed || 0;
      stats.pending += byReview.pending || 0;
      stats.abnormal += byReview.abnormal || 0;
      const tr = document.createElement('tr');
      const cells = [
        b.batch_no, b.product_name || b.product_id, cnt,
        byStatus.done || 0, byStatus.failed || 0,
        byReview.pending || 0, byReview.abnormal || 0,
        (b.created_at || '').replace('T', ' ').slice(0, 19),
      ];
      cells.forEach(c => { const td = document.createElement('td'); td.textContent = c; tr.appendChild(td); });
      const tdAction = document.createElement('td');
      tdAction.className = 'table-actions';
      const btnReview = document.createElement('button');
      btnReview.className = 'link-btn'; btnReview.textContent = '复核';
      btnReview.addEventListener('click', () => enterReview(b.id));
      const btnExport = document.createElement('button');
      btnExport.className = 'link-btn'; btnExport.textContent = '导出CSV';
      btnExport.addEventListener('click', () => window.open('/api/batches/' + b.id + '/export?format=csv'));
      const btnJson = document.createElement('button');
      btnJson.className = 'link-btn'; btnJson.textContent = 'JSON';
      btnJson.addEventListener('click', () => window.open('/api/batches/' + b.id + '/export?format=json'));
      const btnDel = document.createElement('button');
      btnDel.className = 'link-btn danger'; btnDel.textContent = '删除';
      btnDel.addEventListener('click', async () => {
        if (!confirm('确定删除批次 ' + b.batch_no + ' ？将同步清理对应文件。')) return;
        await api('/api/batches/' + b.id, { method: 'DELETE' });
        loadHistory();
      });
      tdAction.appendChild(btnReview); tdAction.appendChild(btnExport); tdAction.appendChild(btnJson); tdAction.appendChild(btnDel);
      tr.appendChild(tdAction);
      tbody.appendChild(tr);
    }
    renderStatCards(document.getElementById('stats-row'), stats);
  }
  document.getElementById('history-search').addEventListener('input', loadHistory);

  // ---------- 模型状态 ----------
  async function loadModelStatus() {
    try {
      const data = await api('/api/model');
      const grid = document.getElementById('status-grid');
      grid.innerHTML = '';
      const m = data.model || {};
      const p = data.product || {};
      const stateMap = { idle: '未加载（待首次推理）', loading: '加载中', ready: '已就绪', error: '加载失败' };
      const st = m.state;
      const stateVal = stateMap[st] || st;
      const stateCls = st === 'ready' ? 'ok' : (st === 'error' ? 'err' : 'warn');
      const items = [
        ['模型状态', stateVal, stateCls],
        ['产品', p.product_name || '—', ''],
        ['视角', p.view || '—', ''],
        ['适配器 β', p.beta != null ? p.beta : '—', ''],
        ['运行设备', m.device || '—', ''],
        ['模型版本', m.version || '—', ''],
        ['模型根目录', m.model_root || '—', ''],
        ['校准状态', p.calibrated ? '已校准' : '未校准（仅辅助复核）', 'warn'],
        ['最近错误', m.last_error || '无', m.last_error ? 'err' : ''],
      ];
      items.forEach(([label, value, cls]) => {
        const div = document.createElement('div');
        div.className = 'status-item';
        const l = document.createElement('div'); l.className = 'label'; l.textContent = label;
        const v = document.createElement('div'); v.className = 'value ' + cls; v.textContent = value;
        div.appendChild(l); div.appendChild(v);
        grid.appendChild(div);
      });
      const warn = document.getElementById('model-warning');
      if (st === 'error') {
        warn.className = 'model-warning error';
        warn.textContent = '模型未就绪：' + (m.last_error || '未知错误') + '。请检查 models_config/config.json 中 model_root 配置与权重文件。';
      } else if (st === 'idle') {
        warn.className = 'model-warning';
        warn.textContent = '模型尚未加载，将在首次检测时自动加载（需等待数秒）。';
      } else {
        warn.className = 'model-warning';
        warn.textContent = '当前模型未校准，检测结果仅供人工辅助复核，不构成合格放行依据。';
      }
    } catch (e) {
      document.getElementById('model-warning').className = 'model-warning error';
      document.getElementById('model-warning').textContent = '无法连接后端服务，请确认系统已启动。';
    }
  }

  // ---------- 模型与实验页 ----------
  const expLoaded = {};
  async function loadExperiment() {
    // 标签切换
    const tabs = document.querySelectorAll('.exp-tab');
    tabs.forEach(t => {
      t.onclick = () => {
        tabs.forEach(x => x.classList.remove('active'));
        t.classList.add('active');
        document.querySelectorAll('.exp-panel').forEach(p => p.classList.remove('active'));
        document.getElementById('exp-' + t.dataset.tab).classList.add('active');
        loadExpTab(t.dataset.tab);
      };
    });
    loadExpTab('principle');
  }

  function loadExpTab(tab) {
    if (expLoaded[tab]) return;
    expLoaded[tab] = true;
    const loaders = {
      principle: loadExpPrinciple,
      training: loadExpTraining,
      selection: loadExpSelection,
      test: loadExpTest,
      ablation: loadExpAblation,
    };
    if (loaders[tab]) loaders[tab]();
  }

  async function loadExpPrinciple() {
    const d = await api('/api/experiment/principle');
    const body = document.getElementById('exp-principle-body');
    const items = [
      ['主干网络', d.backbone],
      ['方法', d.method],
      ['适配器', d.adapter],
      ['基线对比', d.baseline],
      ['打分方式', d.scoring],
      ['实时演示 β', d.beta],
      ['训练参考样本', d.train + ' 张（正常件）'],
      ['验证样本', d.val + ' 张'],
      ['最大训练步数', d.max_steps],
      ['训练设备', d.device],
    ];
    let html = '<div class="principle-grid">';
    items.forEach(([k, v]) => {
      html += '<div class="principle-item"><div class="p-label">' + k + '</div><div class="p-value">' + v + '</div></div>';
    });
    html += '</div>';
    html += '<div class="principle-note"><b>原理简述：</b>以冻结的 DINOv2 主干提取通用视觉特征，'
      + '在正常件参考样本上训练一个轻量线性残差适配器 A，使特征在光照变化下保持一致（光照一致性线性残差适配 ICLRA）。'
      + '检测时计算待测图像与参考库的 32×32 近邻距离网格，网格最大值即异常得分。'
      + '分数越高越值得优先复查，但分数不是缺陷概率；热力图为局部响应，不代表精确缺陷边界。</div>';
    body.innerHTML = html;
  }

  // 通用折线图（内联 SVG，含数据点、悬浮数值、最优标记）
  function drawLineChart(el, series, opts) {
    opts = opts || {};
    const W = 680, H = 320, padL = 52, padR = 18, padT = 20, padB = 48;
    const xmin = opts.xmin != null ? opts.xmin : Math.min.apply(null, series.map(s => Math.min.apply(null, s.x)));
    const xmax = opts.xmax != null ? opts.xmax : Math.max.apply(null, series.map(s => Math.max.apply(null, s.x)));
    let ymin = Infinity, ymax = -Infinity;
    series.forEach(s => s.y.forEach(v => { if (v != null) { ymin = Math.min(ymin, v); ymax = Math.max(ymax, v); } }));
    if (!isFinite(ymin)) { ymin = 0; ymax = 1; }
    if (opts.ymin != null) ymin = opts.ymin;
    if (opts.ymax != null) ymax = opts.ymax;
    const px = x => padL + (x - xmin) / (xmax - xmin) * (W - padL - padR);
    const py = y => padT + (1 - (y - ymin) / (ymax - ymin)) * (H - padT - padB);
    const xspan = (xmax - xmin) || 1;
    const xfmtVal = opts.xfmt || (v => Math.round(v));

    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">';
    // 网格线
    for (let i = 0; i <= 4; i++) {
      const y = ymin + (ymax - ymin) * i / 4;
      svg += '<line x1="' + padL + '" y1="' + py(y) + '" x2="' + (W - padR) + '" y2="' + py(y) + '" stroke="#e8edf3" stroke-width="1"/>';
      svg += '<text x="' + (padL - 8) + '" y="' + (py(y) + 4) + '" text-anchor="end" font-size="10" fill="#9aa7b5">' + fmtNum(y) + '</text>';
    }
    // 曲线 + 数据点（带悬浮提示）
    series.forEach((s, si) => {
      let d = '';
      s.y.forEach((v, i) => {
        if (v == null) return;
        d += (d ? 'L' : 'M') + px(s.x[i]).toFixed(1) + ' ' + py(v).toFixed(1);
      });
      svg += '<path d="' + d + '" fill="none" stroke="' + s.color + '" stroke-width="2"/>';
      // 数据点（点数适中才绘制，避免过密）
      const stride = Math.max(1, Math.round(s.y.length / 80));
      s.y.forEach((v, i) => {
        if (v == null) return;
        if (i % stride !== 0 && i !== s.y.length - 1) return;
        const cx = px(s.x[i]).toFixed(1), cy = py(v).toFixed(1);
        const tip = escapeHtml(s.name) + '：' + (opts.xfmt ? opts.xfmt(s.x[i]) : s.x[i]) + ' → ' + fmtNum(v);
        svg += '<circle cx="' + cx + '" cy="' + cy + '" r="2.6" fill="' + s.color + '" data-tip="' + tip + '" class="pt"/>';
      });
      // 最优标记（可选）
      if (opts.mark && opts.mark.si === si && opts.mark.x != null) {
        const ix = s.x.findIndex(x => Math.abs(x - opts.mark.x) < (xspan / 1000 + 1e-9));
        if (ix >= 0 && s.y[ix] != null) {
          const mx = px(s.x[ix]), my = py(s.y[ix]);
          const label = opts.mark.label || '最优';
          svg += '<circle cx="' + mx.toFixed(1) + '" cy="' + my.toFixed(1) + '" r="5" fill="none" stroke="#e04b4b" stroke-width="2"/>';
          // 根据横向位置动态选择文字锚点，避免超出画布
          const lw = label.length * 6.5;
          let anchor = 'middle', tx = mx;
          if (mx + lw > W - padR - 2) { anchor = 'end'; tx = mx - 8; }
          else if (mx - lw < padL + 2) { anchor = 'start'; tx = mx + 8; }
          let ty = my - 12;
          if (ty < padT + 10) ty = my + 18;  // 顶部太挤则放到点下方
          svg += '<text x="' + tx.toFixed(1) + '" y="' + ty + '" text-anchor="' + anchor + '" font-size="11" fill="#e04b4b" font-weight="700" stroke="#fff" stroke-width="3" paint-order="stroke">' + escapeHtml(label) + '</text>';
        }
      }
    });
    // X 轴刻度
    const xTicks = 5;
    for (let i = 0; i <= xTicks; i++) {
      const x = xmin + (xmax - xmin) * i / xTicks;
      const xlbl = xfmtVal(x);
      svg += '<text x="' + px(x) + '" y="' + (H - padB + 16) + '" text-anchor="middle" font-size="10" fill="#9aa7b5">' + xlbl + '</text>';
    }
    svg += '<text x="' + (W / 2) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="11" fill="#9aa7b5">' + (opts.xlabel || '训练步数') + '</text>';
    svg += '</svg>';
    let legend = '<div class="chart-legend">';
    series.forEach(s => {
      legend += '<div class="lg-item"><span class="lg-swatch" style="background:' + s.color + '"></span>' + s.name + '</div>';
    });
    legend += '</div>';
    el.innerHTML = legend + svg;
    bindChartTips(el);
  }

  function escapeHtml(str) {
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // 绑定悬浮提示（SVG 内 .pt 圆点 → 提示框）
  function bindChartTips(el) {
    const tip = document.createElement('div');
    tip.className = 'chart-tip';
    el.style.position = el.style.position || 'relative';
    el.appendChild(tip);
    el.querySelectorAll('svg .pt').forEach(c => {
      c.addEventListener('mousemove', ev => {
        const r = el.querySelector('svg').getBoundingClientRect();
        const vb = el.querySelector('svg').viewBox.baseVal;
        const sx = r.width / vb.width, sy = r.height / vb.height;
        tip.textContent = c.dataset.tip;
        tip.classList.add('show');
        tip.style.left = (c.getBoundingClientRect().left - r.left) + 'px';
        tip.style.top = (c.getBoundingClientRect().top - r.top) + 'px';
      });
      c.addEventListener('mouseleave', () => tip.classList.remove('show'));
    });
  }

  function fmtNum(v) {
    if (v == null) return '—';
    if (Math.abs(v) >= 1) return v.toFixed(2);
    if (Math.abs(v) >= 0.01) return v.toFixed(3);
    return v.toExponential(1);
  }

  async function loadExpTraining() {
    const d = await api('/api/experiment/training');
    document.getElementById('exp-training-desc').innerHTML =
      '主实验（β=0.10）训练损失曲线。训练 ' + d.train + ' 张正常件参考、' + d.val + ' 张验证，'
      + '最大 ' + d.max_steps + ' 步，按验证损失早停，最终采用第 ' + d.steps_used + ' 步权重'
      + '（最佳验证损失 ' + (d.best_val != null ? d.best_val.toFixed(5) : '—') + '）。';
    drawLineChart(document.getElementById('exp-training-chart'),
      [{ name: '训练损失', color: '#2f80ed', x: d.steps, y: d.loss }],
      { ymin: 0 });
  }

  async function loadExpSelection() {
    const d = await api('/api/experiment/selection');
    const el = document.getElementById('exp-selection-desc');
    const bestBeta = Number(d.best);
    el.innerHTML = '带标签验证集选优：比较 β ∈ {0.00, 0.05, 0.10, 0.20, 0.50} 的验证 AUROC/AP，'
      + '选最优 β=' + d.best + '（验证 AUROC ' + d.validation[d.best].AUROC.toFixed(4)
      + ' / AP ' + d.validation[d.best].AP.toFixed(4) + '）。'
      + '注：Bird 单独选优 β=' + d.best + ' <b>未部署</b>，实时演示沿用主实验 β=0.10。';
    // 验证指标曲线（AUROC 折线 + AP 折线，按 β 顺序，标记最优点）
    const betas = d.betas.map(Number);
    const aurocSeries = { name: '验证 AUROC', color: '#2f80ed', x: betas, y: d.auroc };
    const apSeries = { name: '验证 AP', color: '#1fb6a5', x: betas, y: d.ap };
    drawLineChart(document.getElementById('exp-selection-chart'),
      [aurocSeries, apSeries],
      { xmin: 0, xmax: 0.5, ymin: 0.5, ymax: 0.9, xlabel: 'β', xfmt: v => v.toFixed(2),
        mark: { si: 0, x: bestBeta, label: '最优 β=' + d.best } });

    // 各 β 训练损失曲线
    const h = await api('/api/experiment/histories');
    const colors = { '0.00': '#9aa7b5', '0.05': '#e8a23a', '0.10': '#2f80ed', '0.20': '#8b5cf6', '0.50': '#e04b4b' };
    const series = [];
    ['0.00', '0.05', '0.10', '0.20', '0.50'].forEach(b => {
      if (h[b]) series.push({ name: 'β=' + b, color: colors[b], x: h[b].steps, y: h[b].loss });
    });
    const hbox = document.getElementById('exp-selection-history-chart');
    hbox.innerHTML = '<div class="chart-title">各 β 训练损失曲线（早停点不同）</div>';
    const sub = document.createElement('div');
    hbox.appendChild(sub);
    drawLineChart(sub, series, { ymin: 0 });
  }

  async function loadExpTest() {
    const t = await api('/api/experiment/test');
    const s = await api('/api/experiment/split');
    const body = document.getElementById('exp-test-body');
    let html = '';

    // 样本划分（按来源分区，不填 0）
    if (s) {
      html += '<div class="split-bars">';
      const parts = [
        ['train', 's-train', '训练集（正常件）'],
        ['early_stop', 's-train', '早停监测集'],
        ['validation', 's-val', '带标签验证集'],
        ['test', 's-test', '留出测试集'],
      ];
      parts.forEach(([k, cls, label]) => {
        const d = s[k];
        if (!d) return;
        html += '<div class="split-bar ' + cls + '"><div class="s-num">' + d.count + '</div><div class="s-label">' + label + '</div><div class="s-src">' + d.source + '</div></div>';
      });
      html += '</div>';
    }

    // 留出测试集（284 张，选优实验，β=0.50，未部署）
    html += '<div class="exp-subtitle">留出测试集（284 张 · 选优实验固定 β=0.50 · 未部署）</div>';
    html += '<div class="metric-cards">';
    const h = t.heldout;
    [['F0 基线', 'm-f0', h.F0], ['ICLRA（β=' + h.best_beta + '）', 'm-iclra', h.ICLRA_best]].forEach(([name, cls, m]) => {
      html += '<div class="metric-card ' + cls + '"><div class="m-model">' + name + ' AUROC</div><div class="m-num">' + (m && m.AUROC != null ? m.AUROC.toFixed(4) : '—') + '</div><div class="m-label">AUROC</div></div>';
      html += '<div class="metric-card ' + cls + '"><div class="m-model">' + name + ' AP</div><div class="m-num">' + (m && m.AP != null ? m.AP.toFixed(4) : '—') + '</div><div class="m-label">AP</div></div>';
    });
    html += '</div>';
    html += '<div class="exp-desc">' + (h.note || '') + '</div>';

    // 演示留出图（10 张，β=0.10 在线演示模型，单独标注）
    html += '<div class="exp-subtitle" style="margin-top:20px;">演示留出图（10 张 · 在线演示模型 β=0.10）</div>';
    html += '<div class="metric-cards">';
    const d = t.demo;
    [['F0 基线', 'm-f0', d.F0], ['ICLRA（β=' + d.beta + '）', 'm-iclra', d.ICLRA]].forEach(([name, cls, m]) => {
      html += '<div class="metric-card ' + cls + '"><div class="m-model">' + name + ' AUROC</div><div class="m-num">' + (m && m.AUROC != null ? m.AUROC.toFixed(4) : '—') + '</div><div class="m-label">AUROC</div></div>';
      html += '<div class="metric-card ' + cls + '"><div class="m-model">' + name + ' AP</div><div class="m-num">' + (m && m.AP != null ? m.AP.toFixed(4) : '—') + '</div><div class="m-label">AP</div></div>';
    });
    html += '</div>';
    html += '<div class="exp-desc">' + (d.note || '') + '</div>';

    body.innerHTML = html;
  }

  async function loadExpAblation() {
    const a = await api('/api/experiment/ablation');
    const ar = await api('/api/experiment/archive');
    document.getElementById('exp-ablation-desc').innerHTML = a.note;
    // 消融：AUROC 与 AP 随 β 变化
    const betas = a.data.map(d => d.beta);
    drawLineChart(document.getElementById('exp-ablation-chart'), [
      { name: 'AUROC', color: '#2f80ed', x: betas, y: a.data.map(d => d.AUROC) },
      { name: 'AP', color: '#1fb6a5', x: betas, y: a.data.map(d => d.AP) },
    ], { xmin: 0, xmax: 0.5, ymin: 0.7, ymax: 0.85, xlabel: 'β', xfmt: v => v.toFixed(2) });

    // M²AD 十类归档宏平均（标明来源）
    if (ar && ar.macro_avg) {
      const ma = ar.macro_avg;
      const elMacro = document.getElementById('exp-archive-macro');
      elMacro.innerHTML = '<b>' + ma.name + '</b>（' + ma.count + ' 类，来源 archive.csv.gz 复算，离线实验口径）：'
        + ' F0 AUROC <b>' + ma.F0.AUROC.toFixed(4) + '</b> → ICLRA AUROC <b>' + ma.ICLRA.AUROC.toFixed(4) + '</b>'
        + '（ΔAUROC ' + (ma.dAUROC > 0 ? '+' : '') + ma.dAUROC.toFixed(4) + '）；'
        + ' F0 AP ' + ma.F0.AP.toFixed(4) + ' → ICLRA AP ' + ma.ICLRA.AP.toFixed(4) + '。'
        + ' 注：为历史归档指标，不代表实时推理，也不代表 β=0.10 演示模型在留出测试集上的表现。';
    }

    // 归档柱状图（F0 vs ICLRA AUROC）
    if (ar && ar.categories) {
      drawGroupedBar(document.getElementById('exp-archive-chart'), ar.categories);
      const tbody = document.getElementById('exp-archive-tbody');
      tbody.innerHTML = '';
      ar.categories.forEach(c => {
        const tr = document.createElement('tr');
        const dAUROC = c.dAUROC;
        [c.category, c.group, (c.F0.AUROC != null ? c.F0.AUROC.toFixed(4) : '—'),
         (c.ICLRA.AUROC != null ? c.ICLRA.AUROC.toFixed(4) : '—'),
         (dAUROC > 0 ? '+' : '') + dAUROC.toFixed(4), c.samples].forEach(v => {
          const td = document.createElement('td'); td.textContent = v; tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
    }
  }

  // 分组柱状图（F0 vs ICLRA，含悬浮数值）
  function drawGroupedBar(el, categories) {
    const W = 680, H = 320, padL = 52, padR = 18, padT = 18, padB = 80;
    const n = categories.length;
    const groupW = (W - padL - padR) / n;
    const barW = Math.min(18, groupW * 0.32);
    const ymin = 0, ymax = 1;
    const py = y => padT + (1 - (y - ymin) / (ymax - ymin)) * (H - padT - padB);
    let svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">';
    for (let i = 0; i <= 4; i++) {
      const y = ymin + (ymax - ymin) * i / 4;
      svg += '<line x1="' + padL + '" y1="' + py(y) + '" x2="' + (W - padR) + '" y2="' + py(y) + '" stroke="#e8edf3" stroke-width="1"/>';
      svg += '<text x="' + (padL - 8) + '" y="' + (py(y) + 4) + '" text-anchor="end" font-size="10" fill="#9aa7b5">' + y.toFixed(1) + '</text>';
    }
    categories.forEach((c, i) => {
      const cx = padL + groupW * i + groupW / 2;
      const f0h = c.F0.AUROC != null ? c.F0.AUROC : 0;
      const ich = c.ICLRA.AUROC != null ? c.ICLRA.AUROC : 0;
      svg += '<rect x="' + (cx - barW - 2) + '" y="' + py(f0h) + '" width="' + barW + '" height="' + (py(0) - py(f0h)) + '" fill="#b8c6d8" data-tip="' + escapeHtml(c.category) + ' F0 基线：' + (c.F0.AUROC != null ? c.F0.AUROC.toFixed(4) : '—') + '" class="pt"/>';
      svg += '<rect x="' + (cx + 2) + '" y="' + py(ich) + '" width="' + barW + '" height="' + (py(0) - py(ich)) + '" fill="#1fb6a5" data-tip="' + escapeHtml(c.category) + ' ICLRA：' + (c.ICLRA.AUROC != null ? c.ICLRA.AUROC.toFixed(4) : '—') + '" class="pt"/>';
      svg += '<text x="' + cx + '" y="' + (H - padB + 22) + '" text-anchor="middle" font-size="10" fill="#9aa7b5" transform="rotate(-35 ' + cx + ' ' + (H - padB + 22) + ')">' + c.category + '</text>';
    });
    svg += '</svg>';
    el.innerHTML = '<div class="chart-legend"><div class="lg-item"><span class="lg-swatch" style="background:#b8c6d8"></span>F0 基线</div><div class="lg-item"><span class="lg-swatch" style="background:#1fb6a5"></span>ICLRA</div></div>' + svg;
    bindChartTips(el);
  }

  // ---------- 使用说明 ----------
  function loadHelp() {
    const body = document.getElementById('help-body');
    const steps = [
      ['进入系统', '运行「启动系统.bat」或执行后端命令后，浏览器访问 http://127.0.0.1:8796（本机离线，无需联网、无需登录）。'],
      ['一键体验检测', '在「检测工作台」点击「检测示例图片」可自动建批并对单张孔洞示例做真实推理；点击「批量检测 10 张示例」可批量检测含正常与缺陷的样本。'],
      ['上传本地图片', '拖入或点击选择本地 PNG/JPEG/WebP 图片（每批 ≤50 张），可自填批次号与工件号（留空自动生成），点击「开始检测」。'],
      ['结果复核', '检测完成后自动进入「结果复核」，按 ICLRA 得分降序排列。支持原图/叠加图切换、提亮、缩放、拖拽、透明度调节与 F0 对比；判断为正常/异常/待复拍并填写备注。'],
      ['历史与导出', '在「批次与历史」可检索、复核、导出 CSV/JSON 检测记录，删除批次会同步清理文件。重启后记录仍可查询。'],
      ['模型与实验', '「模型与实验」页展示模型原理、训练损失曲线与早停、验证集选优、测试集评估、消融实验与十类归档性能，均为真实实验数据。'],
    ];
    let html = '<div class="help-steps">';
    steps.forEach(([t, d]) => {
      html += '<div class="help-step"><div class="h-title">' + t + '</div><div class="h-desc">' + d + '</div></div>';
    });
    html += '</div>';
    html += '<div class="principle-note" style="margin-top:16px;"><b>重要提示：</b>当前模型（M²AD Bird，view120，β=0.10）<b>未校准阈值</b>，'
      + '检测结果仅供人工辅助复核，不自动判定合格，不构成放行依据。分数越高越值得优先复查，'
      + '但分数不是缺陷概率；热力图为局部响应，不代表精确缺陷边界。</div>';
    body.innerHTML = html;
  }

  // ---------- 初始化 ----------
  async function init() {
    await refreshModelChip();
    await loadProductInfo();
    await refreshHomeDashboard();
    loadHelp();
    setInterval(refreshModelChip, 5000);
  }
  init();
})();
