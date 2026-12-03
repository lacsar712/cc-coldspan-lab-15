/* 冷链跨段 · 交班贯验 */
(function () {
  CS.bindPage({
    active: 'surveys',
    apiBase: '/api/surveys',
    preferredKeys: [
      'id', 'survey_no', 'box_code', 'kit_light', 'status', 'concluded_at',
      'writeback_cert_no', 'writeback_reject_reason',
    ],
    formMap: {

    },
  });

  // f15 · 回写席四下：确认贯验已通过 → 触发回写 → 证列表看有效证 → 证详情对证号。
  // 后端形态：证号键封冷链快照表；拦废拒因回刷贯验详情；
  // 串废影子进中转旁路账册双轨；回写册改读旁路指纹集活证条。
  function f15Out(msg, isErr) {
    const el = document.getElementById('f15-out');
    if (!el) return;
    el.textContent = msg;
    el.style.color = isErr ? 'var(--bad, #b42318)' : '';
  }

  async function runWriteback() {
    const box = (document.getElementById('f15-box')?.value || '肥冷袋25').trim();
    const cert = (document.getElementById('f15-cert')?.value || 'RC-F15-25').trim();
    const seat = (document.getElementById('f15-seat')?.value || '贯验席').trim();
    if (!CS.canWrite()) {
      CS.flash('观察员只读，不能触发回写', true);
      return;
    }
    f15Out('回写进行中：封快照、双写账册…');
    try {
      const r = await CS.api('POST', '/api/f15/writeback', {
        box_code: box,
        cert_no: cert,
        seat: seat,
        request_id: `UI-${Date.now()}`,
      });
      const lines = [];
      lines.push(`回写裁决：${r.rejected ? '已拦回废证，拒因已写在贯验详情' : '登记印戳'}`);
      lines.push(`对准证号键：${r.cert_no} @ ${r.box_code}`
        + `（冷链快照 #${r.snapshot ? r.snapshot.id : '-'}，指纹 ${r.fingerprint || '-'}）`);
      lines.push(`被点中的那一挂当前证面：${r.pinned_cert ? r.pinned_cert.status : '未对准任何活证'}`);
      if (r.reason) lines.push(`拒因：${r.reason}`);
      lines.push(`双轨账册 ${r.ledger.length} 条；串废影子 ${r.shadow.length} 条：`
        + (r.shadow.map((s) => `${s.cert_no}(${s.status})`).join('、') || '无'));
      lines.push(`影子对账：clean=${r.reconcile.clean}，cross_voided=${JSON.stringify(r.reconcile.cross_voided)}，`
        + `mismatches=${JSON.stringify(r.reconcile.mismatches)}`);
      f15Out(lines.join('\n'));
      CS.flash(r.rejected ? '回写已拦：有效正式证未被废，拒因已入贯验详情' : '回写已登记');
      document.getElementById('btn-refresh')?.click();
    } catch (e) {
      f15Out('回写被拒：' + (e.message || e), true);
      CS.flash(String(e.message || e), true);
    }
  }

  async function loadLedger() {
    const box = (document.getElementById('f15-box')?.value || '肥冷袋25').trim();
    try {
      const data = await CS.api('GET', `/api/f15/ledger?box_code=${encodeURIComponent(box)}`);
      const lines = [`回写册（正式轨 + 旁路轨）共 ${data.items.length} 条：`];
      for (const it of data.items.slice(0, 20)) {
        lines.push(`- [${it.track}/${it.op}/${it.outcome}] ${it.cert_no}`
          + `（证id=${it.cert_row_id ?? '-'}）${it.reason ? '｜' + it.reason : ''}`);
      }
      lines.push('', '旁路指纹集 · 活证条：');
      for (const f of data.fingerprint_live.slice(0, 20)) {
        lines.push(`- ${f.cert_no}：封签状态=${f.sealed_status} → 当前证面=${f.live_status ?? '证行缺失'}`
          + `（命中 ${f.hit_count} 次）`);
      }
      lines.push('', `影子对账：clean=${data.reconcile.clean}，`
        + `cross_voided=${JSON.stringify(data.reconcile.cross_voided)}`);
      f15Out(lines.join('\n'));
    } catch (e) {
      f15Out(String(e.message || e), true);
    }
  }

  document.getElementById('btn-f15-writeback')?.addEventListener('click', runWriteback);
  document.getElementById('btn-f15-ledger')?.addEventListener('click', loadLedger);
})();
