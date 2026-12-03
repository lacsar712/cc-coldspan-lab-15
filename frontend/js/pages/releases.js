/* 冷链跨段 · 放行证 */
(function () {
  CS.bindPage({
    active: 'releases',
    apiBase: '/api/releases',
    preferredKeys: ['id', 'cert_no', 'box_code', 'cert_kind', 'status', 'valid', 'issued_at'],
    formMap: {

    },
  });

  // f15 · 有效正式证权威读口：有效性只跟随证面 status=正式（valid）。
  // 作废证 cert_kind 仍可能是「正式」，但绝不再糊进有效证栏。
  async function loadActiveFormal() {
    const host = document.getElementById('active-formal-table');
    const note = document.getElementById('active-formal-note');
    if (!host) return;
    try {
      const data = await CS.api('GET', '/api/releases/active-formal');
      const items = data.items || [];
      if (!items.length) {
        host.innerHTML = '<p class="empty">当前无有效正式放行证（status=正式）</p>';
      } else {
        let html = '<table><thead><tr>'
          + '<th>放行证号</th><th>箱号</th><th>证类</th><th>证面状态</th><th>有效标记</th><th>作废原因</th>'
          + '</tr></thead><tbody>';
        for (const c of items) {
          const validBadge = c.valid
            ? '<span class="badge st-ok">有效</span>'
            : '<span class="badge st-bad">非有效</span>';
          html += '<tr>'
            + `<td>${CS.esc(c.cert_no)}</td>`
            + `<td>${CS.esc(c.box_code)}</td>`
            + `<td>${CS.esc(c.cert_kind)}</td>`
            + `<td>${CS.statusBadge(c.status)}</td>`
            + `<td>${validBadge}</td>`
            + `<td>${CS.esc(c.void_reason || '')}</td>`
            + '</tr>';
        }
        html += '</tbody></table>';
        host.innerHTML = html;
      }
      if (note) {
        note.textContent = `权威活证读口 /api/releases/active-formal：${items.length} 张有效正式证；`
          + '有效性只认 status=正式，作废证不进入本栏。';
      }
    } catch (e) {
      host.innerHTML = `<p class="empty">活证读口加载失败：${CS.esc(String(e.message || e))}</p>`;
    }
  }

  document.getElementById('btn-active-formal')?.addEventListener('click', loadActiveFormal);
  CS.ready(loadActiveFormal);
})();
