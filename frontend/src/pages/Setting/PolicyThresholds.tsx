import { useCallback, useEffect, useMemo, useState } from "react";
import { ipControlApi } from "../../api/ipControlApi";
import type { PolicyGroup, PolicyItem, PolicyVersion } from "../../api/ipControlApi";

/**
 * 風控門檻頁籤（round 24 PR④）。
 *
 * 「門檻」= 未來如何判定（版本化、可回溯）；「規則」= 目前已生效的限制。
 * 這一頁只改判定標準：不重計已開的窗、不解除既有封鎖（後端已保證，
 * 這裡的文案也要講清楚，避免管理員以為改完就等於馬上生效）。
 */

const ADVANCED = new Set(['慢速規則', '共編 WebSocket']);
const SECONDS = (seconds: number) => seconds >= 60 && seconds % 60 === 0
  ? `${seconds} 秒（${seconds / 60} 分鐘）` : `${seconds} 秒`;

export default function PolicyThresholds() {
  const [groups, setGroups] = useState<PolicyGroup[]>([]);
  const [version, setVersion] = useState<number | null>(null);
  const [history, setHistory] = useState<PolicyVersion[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [resetIds, setResetIds] = useState<string[]>([]);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const apply = useCallback((data: { version: number; groups: PolicyGroup[] }) => {
    setGroups(data.groups);
    setVersion(data.version);
  }, []);

  const load = useCallback(() => ipControlApi.policies(), []);
  const loadHistory = useCallback(() => ipControlApi.policyHistory().catch(() => [] as PolicyVersion[]), []);

  useEffect(() => {
    let alive = true;
    void load().then((data) => alive && apply(data)).catch(() => alive && setNotice({ text: '讀取門檻失敗', ok: false }));
    void loadHistory().then((h) => alive && setHistory(h));
    return () => { alive = false; };
  }, [load, loadHistory, apply]);

  const reload = useCallback(() => {
    void load().then(apply).catch(() => setNotice({ text: '讀取門檻失敗', ok: false }));
    void loadHistory().then(setHistory);
  }, [load, loadHistory, apply]);

  const items = useMemo(() => {
    const map: Record<string, PolicyItem> = {};
    groups.forEach((g) => g.items.forEach((it) => { map[it.id] = it; }));
    return map;
  }, [groups]);

  const windowIds = new Set(Object.values(items).flatMap((item) => item.window_policy_id ? [item.window_policy_id] : []));
  const shownValue = (item: PolicyItem) => drafts[item.id] ?? String(resetIds.includes(item.id) ? item.deployment_value : item.value);
  const invalid = Object.entries(drafts).some(([id, raw]) => {
    const item = items[id];
    const value = Number(raw);
    return !item || raw === '' || !Number.isSafeInteger(value) || value < item.min || value > item.max;
  });

  function input(item: PolicyItem, label: string) {
    return <input type="number" aria-label={label} min={item.min} max={item.max} step={1} disabled={busy}
      value={shownValue(item)} onChange={(e) => {
        const value = e.target.value;
        setDrafts((previous) => ({ ...previous, [item.id]: value }));
        setResetIds((previous) => previous.filter((id) => id !== item.id));
      }} className="w-24 rounded border border-gray-500 bg-gray-700 px-2 py-1 text-white focus:ring-1 focus:ring-cyan-400" />;
  }

  function reset(row: PolicyItem) {
    setDrafts((d) => { const n = { ...d }; delete n[row.id]; return n; });
    setResetIds((ids) => ids.includes(row.id) ? ids : [...ids, row.id]);
  }

  const diff = useMemo(() => {
    const rows: { id: string; label: string; before: number; after: number | 'default'; unit: string }[] = [];
    Object.entries(drafts).forEach(([id, raw]) => {
      const item = items[id];
      if (!item) return;
      const after = raw === '' ? 'default' as const : Number(raw);
      if (after === 'default' ? item.source !== '管理員覆寫' : after === item.value) return;
      rows.push({ id, label: item.label, before: item.value, after, unit: item.unit });
    });
    resetIds.filter((id) => !(id in drafts)).forEach((id) => {
      const item = items[id];
      if (item && item.source === '管理員覆寫') {
        rows.push({ id, label: item.label, before: item.value, after: 'default', unit: item.unit });
      }
    });
    return rows;
  }, [drafts, resetIds, items]);

  const conflict = (err: unknown) => {
    const status = (err as { response?: { status?: number } })?.response?.status;
    const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
    if (status === 409) {
      setNotice({ text: `${detail || '設定已被其他頁面更新'}（未儲存的要求已保留在下方）`, ok: false });
      return true;
    }
    setNotice({ text: detail || '儲存失敗', ok: false });
    return false;
  };

  const save = async () => {
    if (version === null || invalid || !reason.trim() || !diff.length) return;
    setBusy(true);
    setNotice(null);
    try {
      const changes: Record<string, number> = {};
      const reset_ids: string[] = [];
      for (const row of diff) {
        if (row.after === 'default') reset_ids.push(row.id);
        else changes[row.id] = row.after;
      }
      await ipControlApi.updatePolicies({ changes, reset_ids, expected_version: version, reason: reason.trim() });
      setDrafts({});
      setResetIds([]);
      setReason('');
      setNotice({ text: '已儲存。次數門檻用於後續判定；新秒數從下一輪起算。', ok: true });
      reload();
    } catch (e) {
      conflict(e);
    } finally {
      setBusy(false);
    }
  };

  const rollback = async (to: number) => {
    if (version === null) return;
    setBusy(true);
    try {
      const preview = await ipControlApi.previewPolicyRollback(to, version);
      const lines = Object.values(preview.changed).map((row) => `${row.label}：${row.before} → ${row.after}`);
      const reason = window.prompt(
        `回滾至 v${to} 將建立新版本。目前部署設定下的差異：\n${lines.join('\n') || '有效值無差異'}\n請輸入回滾理由：`,
      )?.trim();
      if (!reason) return;
      await ipControlApi.rollbackPolicy({ to_version: to, expected_version: preview.version, reason });
      setNotice({ text: `已回滾，建立新版本`, ok: true });
      reload();
    } catch (e) {
      conflict(e);
    } finally {
      setBusy(false);
    }
  };

  function table(group: PolicyGroup) {
    const heading = group.name === 'IP 違規積分' ? '觸發積分'
      : group.name === '封鎖階梯' ? '封鎖時長'
        : ADVANCED.has(group.name) ? '設定值' : '次數／秒數';
    return <section key={group.name} className="rounded-lg border border-gray-600 bg-gray-700 overflow-x-auto text-white">
      <h3 className="bg-gray-800 px-3 py-2 font-semibold">{group.name}</h3>
      <table className="w-full text-left text-sm">
        <thead className="bg-gray-800"><tr>
          <th scope="col" className="px-3 py-2">項目／計數對象</th>
          <th scope="col" className="px-3 py-2">{heading}</th>
          <th scope="col" className="px-3 py-2">觸發動作</th>
        </tr></thead>
        <tbody>{group.items.filter((item) => !windowIds.has(item.id)).map((item) => {
          const window = item.window_policy_id ? items[item.window_policy_id] : undefined;
          const seconds = window ? Number(shownValue(window)) : item.window_seconds;
          const limit = Number(shownValue(item));
           const fixedEndpoint = item.id.startsWith('endpoint.');
          const sharedReadWrite = item.id === 'endpoint.files_content_read' || item.id === 'endpoint.files_content_write';
          const subject = sharedReadWrite ? '同一 IP，讀寫共用計數'
            : fixedEndpoint ? '同一 IP，依功能分開計數' : item.subject;
          const note = sharedReadWrite ? '讀取與寫入各自套用自己的次數上限。'
            : item.id === 'share.password_failures_per_window' ? '另外受分享密碼驗證的請求限額約束。'
              : item.id === 'score.escalated_block_threshold' ? '未另設時，預設為慢速門檻的兩倍。' : item.depends;
          const action = fixedEndpoint || item.id === 'global.flood_requests_per_ip'
            ? `第 ${limit + 1} 次回 HTTP 429`
            : item.id.startsWith('volume.') ? `第 ${limit + 1} 次進入慢速；第 ${2 * limit + 1} 次觸發封鎖`
              : item.id === 'share.password_failures_per_window' ? `累計 ${limit} 次錯誤後，後續驗證回 HTTP 429` : item.action;
          return <tr key={item.id} className="border-t border-gray-700 align-top">
            <th scope="row" className="px-3 py-2 font-normal">
              <span className="font-medium">{item.label}</span>
               <div className="text-xs">{subject}</div>
            </th>
            <td className="px-3 py-2">
              <div className="flex flex-wrap gap-1.5 items-center">
                {item.editable ? input(item, `${item.label}門檻`) : item.value} {item.unit}
                {window ? <>／ {input(window, `${window.label}（秒）`)} 秒</> : seconds ? <>／ {SECONDS(seconds)}</> : null}
                {[item, window].flatMap((p) => p?.source === '管理員覆寫' && !resetIds.includes(p.id) ? [
                  <button key={p.id} disabled={busy} onClick={() => reset(p)} title={`${p.label}：恢復預設`}
                    aria-label={`${p.label}：恢復預設`} className="rounded bg-gray-700 px-2 py-1 hover:bg-gray-600">↺</button>,
                ] : [])}
              </div>
              <div className="mt-1 text-xs">{item.source}{window && window.source !== item.source ? `／時間窗：${window.source}` : ''}</div>
            </td>
            <td className="px-3 py-2">
              {seconds !== null && seconds > 0 && limit > 0 ? <>{SECONDS(seconds)}內，{action}</> : item.action}
              {window && seconds !== null && seconds > 0 && <div className="text-xs mt-1">
                從第一筆起算，{SECONDS(seconds)}後歸零；中途有新請求也不延後。
              </div>}
               {note && <div className="text-xs mt-1">{note}</div>}
            </td>
          </tr>;
        })}</tbody>
      </table>
      {group.name === '封鎖階梯' && <p className="border-t border-gray-700 px-3 py-2 text-sm">第 7 次起：永久封鎖（唯讀）</p>}
    </section>;
  }

  return (
    <div className="flex flex-col gap-3 rounded-lg bg-gray-700 p-3 text-white">

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span>目前版本 v{version ?? '-'}</span>
        <button onClick={() => setShowHistory((v) => !v)}
          className="px-2 py-1 rounded bg-gray-700 text-white cursor-pointer hover:bg-gray-600">
          {showHistory ? '收合歷史' : '查看歷史與回滾'}
        </button>
        <button onClick={() => { reload(); setNotice(null); }}
          className="px-2 py-1 rounded bg-gray-700 text-white cursor-pointer hover:bg-gray-600">重新載入</button>
        {notice && (
          <span className={notice.ok ? 'text-green-400' : 'text-red-400'}>{notice.text}</span>
        )}
      </div>

      {showHistory && (
        <div className="border border-gray-600 rounded bg-gray-800/60 p-2 max-h-56 overflow-auto">
          {history.length === 0 && <div className="text-xs">尚無版本紀錄（尚未有人覆寫門檻）</div>}
          {history.map((h) => (
            <div key={h.version} className="text-xs border-b border-gray-700 last:border-0 py-1.5 flex items-start gap-2">
              <span className="shrink-0 w-24">{new Date(h.created_at).toLocaleString('zh-TW', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>
              <span className="shrink-0 w-8">v{h.version}</span>
              <span className="shrink-0">{h.action === 'rollback' ? '回滾' : h.action === 'reset' ? '恢復預設' : '修改'}｜{h.actor || '-'}</span>
              <span className="flex-1 min-w-0 break-words">
                {h.reason ? `${h.reason}｜` : ''}
                {Object.values(h.changed).map((c) => `${c.label}:${c.before}→${c.after}`).join('、') || '無實際變更'}
              </span>
              <button disabled={busy} onClick={() => void rollback(h.version)}
                className="shrink-0 px-2 py-0.5 rounded bg-gray-700 hover:bg-gray-600 cursor-pointer disabled:opacity-50">
                回滾至此
              </button>
            </div>
          ))}
        </div>
      )}

      {groups.filter((group) => !ADVANCED.has(group.name)).map(table)}
      <details className="rounded-lg border border-gray-600 bg-gray-700 p-3">
        <summary className="cursor-pointer">進階設定</summary>
        <div className="mt-2 space-y-3">{groups.filter((group) => ADVANCED.has(group.name)).map(table)}</div>
      </details>

      {diff.length > 0 && (
        <div className="border border-cyan-700/60 bg-cyan-900/20 rounded p-3">
          <div className="text-sm text-cyan-200 mb-2">儲存前確認（{diff.length} 項變更）</div>
          <ul className="text-xs list-disc pl-5 mb-2">
            {diff.map((d) => (
              <li key={d.id}>{d.label}：{d.before} → {d.after === 'default' ? `${items[d.id].deployment_value} ${d.unit}（移除覆寫）` : `${d.after} ${d.unit}`}</li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-2">
            <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="變更理由（寫入稽核）"
              className="flex-1 min-w-[200px] bg-gray-700 text-white px-2 py-1.5 rounded border border-gray-600 text-sm focus:outline-none focus:ring-1 focus:ring-cyan-500" />
            <button disabled={busy || invalid || !reason.trim()} onClick={() => void save()}
              className="px-3 py-1.5 rounded bg-cyan-600 text-white text-sm cursor-pointer hover:bg-cyan-500 disabled:opacity-50">
              {busy ? '處理中…' : `儲存為 v${(version ?? 0) + 1}`}
            </button>
            <button disabled={busy} onClick={() => { setDrafts({}); setResetIds([]); }}
              className="px-3 py-1.5 rounded bg-gray-700 text-white text-sm cursor-pointer hover:bg-gray-600">
              還原未儲存
            </button>
          </div>
          {invalid && <p role="alert" className="mt-2 text-white">請輸入設定範圍內的整數。</p>}
        </div>
      )}
    </div>
  );
}
