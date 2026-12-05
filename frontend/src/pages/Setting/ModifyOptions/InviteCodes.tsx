import { useCallback, useEffect, useState } from 'react';
import { Copy, Check, Link2, Plus, Trash2 } from 'lucide-react';
import { accountApi } from '../../../api/accountApi';
import type { InviteCodeItem, InviteQuotaInfo } from '../../../types/index';

export default function InviteCodes() {
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<number | null>(null);
  const [quota, setQuota] = useState<InviteQuotaInfo | null>(null);
  const [invites, setInvites] = useState<InviteCodeItem[]>([]);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await accountApi.listInvites();
      setQuota(data.quota);
      setInvites(data.invites);
    } catch (e: any) {
      setNotice({ text: e?.message || '無法載入邀請碼資訊', ok: false });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const copyText = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 2000);
  };

  const handleCreate = async () => {
    if (creating) return;
    setCreating(true);
    setNotice(null);
    try {
      const res = await accountApi.createInvite();
      setInvites((prev) => [res.invite, ...prev]);
      setQuota(res.quota);
      setNotice({ text: `已生成邀請碼：${res.invite.code}`, ok: true });
    } catch (e: any) {
      setNotice({ text: e?.message || '生成邀請碼失敗', ok: false });
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (item: InviteCodeItem) => {
    if (revokingId !== null) return;
    if (
      !window.confirm(
        `確定撤銷邀請碼 ${item.code}？\n撤銷後此邀請碼將立即失效，並返還 1 組可生成額度。`
      )
    ) {
      return;
    }
    setRevokingId(item.id);
    setNotice(null);
    try {
      const res = await accountApi.revokeInvite(item.id);
      setInvites((prev) => prev.map((x) => (x.id === item.id ? res.invite : x)));
      setQuota(res.quota);
      setNotice({ text: '邀請碼已撤銷，已返還 1 組可生成額度', ok: true });
    } catch (e: any) {
      setNotice({ text: e?.message || '撤銷邀請碼失敗', ok: false });
      load();
    } finally {
      setRevokingId(null);
    }
  };

  const canCreate =
    !loading &&
    !creating &&
    quota !== null &&
    (quota.is_admin || (quota.remaining ?? 0) > 0);

  return (
    <li className="mb-10 ms-4 text-white">
      <div className="absolute w-3 h-3 bg-gray-700 rounded-full mt-1.5 -start-1.5 border border-white"></div>
      <time className="mb-1 text-[2.25rem] sm:text-[2.75rem] font-normal leading-none text-[#1d92ff]">
        邀請碼管理
      </time>

      <p className="mt-3 text-xs sm:text-sm text-gray-300 leading-relaxed">
        每組邀請碼皆為單次有效（僅能供 1 位新使用者完成註冊）。尚未被使用的邀請碼可隨時撤銷並返還額度；一旦被使用（包含開放註冊模式下被填寫），即永久核銷且無法撤銷。
      </p>

      {quota && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-600 bg-gray-800/80 px-4 py-3">
          <div className="text-sm">
            {quota.is_admin ? (
              <span className="text-cyan-300 font-medium">
                管理員帳號：不限生成組數（目前有效／已使用共 {quota.generated} 組）
              </span>
            ) : quota.limit !== null && quota.generated > quota.limit ? (
              <span className="text-gray-200">
                目前已佔用 <strong className="text-cyan-300">{quota.generated}</strong> 組（目前上限{' '}
                <strong>{quota.limit}</strong> 組；先前已生成且未使用的邀請碼仍有效可用）
              </span>
            ) : (
              <span className="text-gray-200">
                已佔用額度：<strong className="text-cyan-300">{quota.generated}</strong> ／{' '}
                <strong>{quota.limit}</strong> 組（剩餘可生成 {quota.remaining} 組
                {typeof quota.revoke_remaining_24h === 'number'
                  ? `，24 小時內剩餘可撤銷 ${quota.revoke_remaining_24h} 次`
                  : ''}
                ）
              </span>
            )}
          </div>

          <button
            type="button"
            onClick={handleCreate}
            disabled={!canCreate}
            className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-cyan-500 to-blue-500 px-4 py-2 text-xs font-semibold text-white shadow hover:opacity-95 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
          >
            <Plus className="h-4 w-4" />
            {creating ? '生成中…' : '生成唯一邀請碼'}
          </button>
        </div>
      )}

      {notice && (
        <div
          className={`mt-3 rounded-lg px-3 py-2 text-xs font-medium ring-1 ${
            notice.ok
              ? 'bg-green-900/40 text-green-300 ring-green-500/40'
              : 'bg-red-900/40 text-red-300 ring-red-500/40'
          }`}
        >
          {notice.text}
        </div>
      )}

      <div className="mt-4 space-y-2.5">
        {loading && <div className="text-sm text-gray-400">載入中…</div>}
        {!loading && invites.length === 0 && (
          <div className="rounded-lg border border-gray-700 bg-gray-800/50 px-4 py-6 text-center text-sm text-gray-400">
            尚未生成任何邀請碼
          </div>
        )}
        {invites.map((item) => {
          const inviteUrl = `${window.location.origin}/login?invite=${encodeURIComponent(item.code)}`;
          return (
            <div
              key={item.id}
              className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 rounded-lg border border-gray-700 bg-gray-800/70 px-4 py-3"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <code className="font-mono text-sm font-semibold tracking-wider text-white select-all break-all">
                    {item.code}
                  </code>
                  {item.revoked ? (
                    <span className="rounded-full bg-red-900/40 px-2.5 py-0.5 text-[11px] font-medium text-red-300 ring-1 ring-red-500/40">
                      已撤銷
                    </span>
                  ) : item.used ? (
                    <span className="rounded-full bg-gray-700 px-2.5 py-0.5 text-[11px] font-medium text-gray-300 ring-1 ring-gray-500/40">
                      已使用
                    </span>
                  ) : (
                    <span className="rounded-full bg-green-900/40 px-2.5 py-0.5 text-[11px] font-medium text-green-300 ring-1 ring-green-500/40">
                      可使用
                    </span>
                  )}
                </div>
                <div className="mt-1 text-xs text-gray-400">
                  {item.revoked ? (
                    <>
                      已於{' '}
                      {item.revoked_at ? new Date(item.revoked_at).toLocaleString('zh-TW') : '-'} 撤銷
                    </>
                  ) : item.used ? (
                    <>
                      已由 <span className="text-gray-200">{item.used_by_username || '已刪除帳號'}</span> 使用
                      {item.used_at
                        ? `（${new Date(item.used_at).toLocaleString('zh-TW')}）`
                        : ''}
                    </>
                  ) : (
                    <>
                      建立於{' '}
                      {item.created_at
                        ? new Date(item.created_at).toLocaleString('zh-TW')
                        : '-'}
                    </>
                  )}
                </div>
              </div>

              {!item.used && !item.revoked && (
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => copyText(item.code, `code-${item.id}`)}
                    className="inline-flex items-center gap-1 rounded bg-gray-700 px-2.5 py-1.5 text-xs text-white hover:bg-gray-600 transition-colors cursor-pointer"
                  >
                    {copiedKey === `code-${item.id}` ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-green-400" />
                        已複製
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" />
                        複製邀請碼
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => copyText(inviteUrl, `link-${item.id}`)}
                    className="inline-flex items-center gap-1 rounded bg-gray-700 px-2.5 py-1.5 text-xs text-white hover:bg-gray-600 transition-colors cursor-pointer"
                  >
                    {copiedKey === `link-${item.id}` ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-green-400" />
                        已複製連結
                      </>
                    ) : (
                      <>
                        <Link2 className="h-3.5 w-3.5" />
                        複製邀請連結
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleRevoke(item)}
                    disabled={revokingId !== null}
                    className="inline-flex items-center gap-1 rounded bg-red-800/80 px-2.5 py-1.5 text-xs text-white hover:bg-red-700 transition-colors disabled:opacity-50 cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    {revokingId === item.id ? '撤銷中…' : '撤銷'}
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </li>
  );
}
