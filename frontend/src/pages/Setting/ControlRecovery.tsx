import { useEffect, useState } from 'react';
import { applyRecovery, recoveryStatus, type RecoveryStatus, type RecoverySubject } from '../../api/ipControlApi';

const input = 'rounded border border-gray-500 bg-gray-800 px-2 py-1.5 text-white';
const button = 'rounded bg-gray-800 px-3 py-1.5 text-white hover:bg-gray-600 disabled:opacity-50';
const errorText = (error: unknown) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : '操作失敗，請重新查詢。';
};

export default function ControlRecovery({ ruleId, close, refresh }: {
  ruleId?: number; close: () => void; refresh: () => Promise<void>;
}) {
  const [kind, setKind] = useState<'ip' | 'user' | 'ip_token'>('ip');
  const [ip, setIp] = useState('');
  const [username, setUsername] = useState('');
  const [token, setToken] = useState('');
  const [result, setResult] = useState<{ subject: RecoverySubject; status: RecoveryStatus }>();
  const [chosen, setChosen] = useState<string[]>([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (ruleId === undefined) return;
    let active = true;
    const subject = { rule_id: ruleId };
    void recoveryStatus(subject).then(status => {
      if (!active) return;
      setResult({ subject, status });
      setChosen(status.rules.some(rule => rule.id === ruleId) ? [`rule:${ruleId}`] : []);
    }).catch(error => { if (active) setMessage(errorText(error)); });
    return () => { active = false; };
  }, [ruleId]);

  async function search() {
    const subject: RecoverySubject = kind === 'user' ? { subject_type: kind, username }
      : kind === 'ip_token' ? { subject_type: kind, ip, token } : { subject_type: kind, ip };
    setBusy(true); setMessage(''); setResult(undefined); setChosen([]);
    try { setResult({ subject, status: await recoveryStatus(subject) }); }
    catch (error) { setMessage(errorText(error)); }
    finally { setBusy(false); }
  }

  async function apply() {
    if (!result || busy || !chosen.length) return;
    setBusy(true); setMessage('');
    try {
      const response = await applyRecovery(result.subject, chosen.filter(id => id.startsWith('rule:')).map(id => Number(id.slice(5))),
        chosen.filter(id => !id.startsWith('rule:')));
      const cleared = result.status.records.filter(row => response.cleared.includes(row.id)).map(row => row.label);
      setMessage([response.released.length ? `已解除 ${response.released.length} 條規則` : '',
        cleared.length ? `已歸零：${cleared.join('、')}` : '', ...response.failed].filter(Boolean).join('；'));
      setResult(undefined); setChosen([]);
      await refresh();
    } catch (error) { setMessage(errorText(error)); }
    finally { setBusy(false); }
  }

  const checkbox = (id: string, text: string) => <label key={id} className="flex items-start gap-2 py-1">
    <input type="checkbox" className="mt-1" checked={chosen.includes(id)} disabled={busy}
      onChange={e => { const checked = e.target.checked; setChosen(prev => checked ? [...prev, id] : prev.filter(value => value !== id)); }} />
    {text}
  </label>;
  const status = result?.status;
  const total = (status?.rules.length ?? 0) + (status?.records.length ?? 0);
  const limited = status?.records.filter(row => row.at_limit) ?? [];

  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
    <section role="dialog" aria-modal="true" aria-labelledby="recovery-title" className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-lg bg-gray-700 p-5 text-white shadow-xl">
      <h3 id="recovery-title" className="mb-3 text-lg font-semibold">解除／歸零</h3>
      {ruleId === undefined && <form onSubmit={e => { e.preventDefault(); void search(); }} className="mb-4 flex flex-wrap gap-2">
        <select aria-label="對象類型" value={kind} disabled={busy} className={input} onChange={e => setKind(e.target.value as typeof kind)}>
          <option value="ip">單一 IP</option><option value="user">帳號</option><option value="ip_token">IP＋分享連結</option>
        </select>
        {kind === 'user' ? <input required aria-label="帳號名稱" placeholder="帳號名稱" value={username} onChange={e => setUsername(e.target.value)} className={input} />
          : <input required aria-label="單一 IP" placeholder="單一 IP" value={ip} onChange={e => setIp(e.target.value)} className={input} />}
        {kind === 'ip_token' && <input required aria-label="完整分享連結識別碼" placeholder="完整分享連結識別碼" value={token} onChange={e => setToken(e.target.value)} className={input} />}
        <button className={button} disabled={busy}>查詢目前狀態</button>
      </form>}
      {message && <p role="status" className="mb-3 rounded bg-gray-800 p-2">{message}</p>}
      {ruleId !== undefined && !status && !message && <p>查詢中…</p>}
      {status && <div className="space-y-3 text-sm">
        <p className="font-semibold">{status.label}</p>
        <section className="rounded bg-gray-800 p-3">
          <h4 className="font-semibold">目前限制</h4>
          {status.rules.map(rule => checkbox(`rule:${rule.id}`, `解除 #${rule.id} ${rule.action === 'block' ? '封鎖' : '慢速'}（${rule.scope === 'full' ? '全站' : rule.scope === 'stream' ? '串流' : '傳輸'}／${rule.direction === 'both' ? '雙向' : rule.direction === 'up' ? '上傳' : '下載'}）`))}
          {limited.map(row => <p key={row.id}>{row.label}：額度已用完，再次請求可能受限。</p>)}
          {!status.rules.length && !limited.length && <p>目前查無可確認的限制。</p>}
        </section>
        <section className="rounded bg-gray-800 p-3">
          <h4 className="font-semibold">可歸零的紀錄</h4>
          {status.records.map(row => checkbox(row.id, `歸零${row.label}（目前 ${row.count}${row.remaining_seconds === null ? '' : `；約 ${row.remaining_seconds} 秒到期`}）`))}
          {!status.records.length && <p>目前沒有可歸零的紀錄。</p>}
        </section>
        {status.warnings.map(warning => <p key={warning}>{warning}</p>)}
        {total > 0 && <button type="button" disabled={busy} className={button} onClick={() => setChosen([
          ...status.rules.map(rule => `rule:${rule.id}`), ...status.records.map(row => row.id),
        ])}>全選適用項目</button>}
      </div>}
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" disabled={busy} className={button} onClick={close}>關閉</button>
        <button type="button" disabled={busy || !status || !chosen.length} className={button} onClick={() => void apply()}>確認執行</button>
      </div>
    </section>
  </div>;
}
