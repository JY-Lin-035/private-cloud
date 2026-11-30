import { useEffect, useMemo, useState } from 'react';
import { Coffee, Copy, Check, X } from 'lucide-react';
import { encodeQrMatrix } from '../utils/qrSvg';

export interface DonateOption {
  key: 'polygon' | 'btc';
  tabLabel: string;
  networkLabel: string;
  networkBadgeClass: string;
  coinsLabel: string;
  warningText: string;
  address: string;
}

interface DonateModalProps {
  polygonAddress?: string;
  btcAddress?: string;
  onClose: () => void;
}

export default function DonateModal({ polygonAddress, btcAddress, onClose }: DonateModalProps) {
  const options = useMemo<DonateOption[]>(() => {
    const list: DonateOption[] = [];
    if (polygonAddress) {
      list.push({
        key: 'polygon',
        tabLabel: 'Polygon（小額推薦）',
        networkLabel: '網路：Polygon (PoS)',
        networkBadgeClass: 'border-purple-400/50 bg-purple-500/20 text-purple-200',
        coinsLabel: '幣種：USDC ／ USDT ／ POL',
        warningText: '轉帳時請務必選擇 Polygon (PoS) 網路，避免跨鏈資產遺失',
        address: polygonAddress,
      });
    }
    if (btcAddress) {
      list.push({
        key: 'btc',
        tabLabel: 'Bitcoin (BTC)',
        networkLabel: '網路：Bitcoin 主網',
        networkBadgeClass: 'border-amber-400/50 bg-amber-500/20 text-amber-200',
        coinsLabel: '幣種：BTC (Native SegWit)',
        warningText: '轉帳時請務必選擇 Bitcoin (BTC) 主網，切勿轉入其他鏈代幣',
        address: btcAddress,
      });
    }
    return list;
  }, [polygonAddress, btcAddress]);

  const [activeKey, setActiveKey] = useState<'polygon' | 'btc'>(() => options[0]?.key ?? 'polygon');
  const [copied, setCopied] = useState(false);

  const current = options.find((o) => o.key === activeKey) ?? options[0];
  const matrix = useMemo(() => (current ? encodeQrMatrix(current.address) : []), [current]);
  const quietZone = 3;
  const viewSize = matrix.length + quietZone * 2;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  if (!current) return null;

  const selectTab = (key: 'polygon' | 'btc') => {
    setActiveKey(key);
    setCopied(false);
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(current.address);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      const textarea = document.createElement('textarea');
      textarea.value = current.address;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  return (
    <div
      className='fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs px-4'
      onClick={onClose}
      role='dialog'
      aria-modal='true'
      aria-labelledby='donate-modal-title'
    >
      <div
        className='relative w-full max-w-md rounded-2xl border border-gray-600 bg-gray-800 p-6 text-left text-white shadow-2xl'
        onClick={(e) => e.stopPropagation()}
      >
        <div className='flex items-center justify-between'>
          <div className='flex items-center gap-2.5'>
            <span className='inline-flex items-center justify-center rounded-full bg-cyan-500/20 p-2 text-cyan-300'>
              <Coffee className='h-5 w-5' />
            </span>
            <h2 id='donate-modal-title' className='text-lg font-bold tracking-wide text-white'>
              請開發者喝杯咖啡
            </h2>
          </div>
          <button
            type='button'
            onClick={onClose}
            aria-label='關閉視窗'
            className='rounded-lg p-1.5 text-gray-300 hover:bg-gray-700 hover:text-white transition-colors cursor-pointer'
          >
            <X className='h-5 w-5' />
          </button>
        </div>

        <p className='mt-2 text-sm text-gray-300 leading-relaxed'>
          喜歡 MeowCloud 嗎？歡迎透過加密貨幣隨喜支持專案開發與伺服器維護！
        </p>

        {options.length > 1 && (
          <div className='mt-4 grid grid-cols-2 gap-1.5 rounded-xl bg-gray-900/80 p-1 border border-gray-700'>
            {options.map((opt) => {
              const active = opt.key === current.key;
              return (
                <button
                  key={opt.key}
                  type='button'
                  onClick={() => selectTab(opt.key)}
                  className={`rounded-lg py-2 px-3 text-xs font-semibold transition-all cursor-pointer ${
                    active
                      ? 'bg-gradient-to-r from-blue-500 to-cyan-500 text-white shadow'
                      : 'text-gray-300 hover:bg-gray-800 hover:text-white'
                  }`}
                >
                  {opt.tabLabel}
                </button>
              );
            })}
          </div>
        )}

        <div className='mt-3.5 flex flex-wrap items-center gap-2 text-xs'>
          <span className={`rounded-md border px-2.5 py-1 font-semibold ${current.networkBadgeClass}`}>
            {current.networkLabel}
          </span>
          <span className='rounded-md border border-cyan-400/50 bg-cyan-500/20 px-2.5 py-1 font-semibold text-cyan-200'>
            {current.coinsLabel}
          </span>
        </div>

        <div className='mt-3.5 flex flex-col items-center rounded-xl border border-gray-700 bg-gray-900/70 p-4'>
          <div className='rounded-xl bg-white p-2 shadow-inner'>
            <svg
              viewBox={`0 0 ${viewSize} ${viewSize}`}
              width='176'
              height='176'
              shapeRendering='crispEdges'
              role='img'
              aria-label={`${current.networkLabel} 收款地址 QR Code`}
            >
              <rect width={viewSize} height={viewSize} fill='#ffffff' />
              {matrix.map((row, r) =>
                row.map((dark, c) =>
                  dark ? (
                    <rect
                      key={`${r}-${c}`}
                      x={c + quietZone}
                      y={r + quietZone}
                      width={1}
                      height={1}
                      fill='#111827'
                    />
                  ) : null
                )
              )}
            </svg>
          </div>
          <p className='mt-2.5 text-xs text-amber-300 font-medium text-center'>{current.warningText}</p>
        </div>

        <div className='mt-4'>
          <div className='text-xs text-gray-300 mb-1.5'>收款地址（點擊可全選或一鍵複製）</div>
          <div className='flex items-center gap-2'>
            <code className='flex-1 rounded-lg border border-gray-600 bg-gray-900 px-3 py-2 text-xs text-gray-100 font-mono break-all select-all'>
              {current.address}
            </code>
            <button
              type='button'
              onClick={handleCopy}
              className='shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-blue-500 to-cyan-500 px-3.5 py-2 text-xs font-semibold text-white shadow hover:opacity-95 transition-opacity cursor-pointer'
            >
              {copied ? (
                <>
                  <Check className='h-4 w-4' />
                  已複製
                </>
              ) : (
                <>
                  <Copy className='h-4 w-4' />
                  複製
                </>
              )}
            </button>
          </div>
        </div>

        <p className='mt-4 border-t border-gray-700 pt-3 text-[11px] text-gray-400 leading-relaxed'>
          說明：本贊助為對開發者個人之自願性小額支持，不涉及任何雲端空間或功能對價，亦非公益勸募行為，恕無法開立抵稅捐款收據或退費。
        </p>
      </div>
    </div>
  );
}
