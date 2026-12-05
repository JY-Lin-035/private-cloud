import { useState, useEffect } from 'react';
import Mail from './ModifyOptions/Mail';
import Password from './ModifyOptions/Password';
import SelfStorage from './ModifyOptions/SelfStorage';
import InviteCodes from './ModifyOptions/InviteCodes';
import { authApi } from '../../api/authApi';

function Account({ layoutClass = "" }: { layoutClass?: string }) {
  const [mode, setMode] = useState<'mail' | 'password' | 'invites' | 'self'>('mail');
  const [isAdmin, setIsAdmin] = useState(false);

  useEffect(() => {
    authApi.checkSession().then((s: any) => setIsAdmin(!!s.authenticated && s.identity === 1)).catch(() => { });
  }, []);

  return (
    <div className={`min-h-screen w-full py-10 flex justify-center items-center ${layoutClass}`}>
      <div className="min-h-[70vh] w-[92vw] sm:w-[85vw] md:w-[75vw] lg:w-[65vw] flex flex-col md:flex-row justify-center items-center">
        <div className="flex flex-wrap flex-row md:flex-col mb-4 md:mb-0 md:mr-6 gap-2">
          <button
            type="button"
            onClick={() => setMode('mail')}
            className="text-white bg-gradient-to-r from-cyan-500 to-blue-500 hover:bg-gradient-to-bl font-medium rounded-lg text-sm px-5 py-2.5 text-center me-2 mb-2 cursor-pointer"
          >
            信箱地址
          </button>
          <button
            type="button"
            onClick={() => setMode('password')}
            className="text-white bg-gradient-to-r from-cyan-500 to-blue-500 hover:bg-gradient-to-bl font-medium rounded-lg text-sm px-5 py-2.5 text-center me-2 mb-2 cursor-pointer"
          >
            密碼
          </button>
          <button
            type="button"
            onClick={() => setMode('invites')}
            className="text-white bg-gradient-to-r from-cyan-500 to-blue-500 hover:bg-gradient-to-bl font-medium rounded-lg text-sm px-5 py-2.5 text-center me-2 mb-2 cursor-pointer"
          >
            邀請碼
          </button>
          {isAdmin && (
            <button
              type="button"
              onClick={() => setMode('self')}
              className="text-white bg-gradient-to-r from-cyan-500 to-blue-500 hover:bg-gradient-to-bl font-medium rounded-lg text-sm px-5 py-2.5 text-center me-2 mb-2 cursor-pointer"
            >
              Self Quota
            </button>
          )}
        </div>

        <div className="w-full md:w-[60%]">
          <ol className="relative border-s border-gray-700">
            {mode === 'mail' && <Mail />}
            {mode === 'password' && <Password />}
            {mode === 'invites' && <InviteCodes />}
            {mode === 'self' && isAdmin && <SelfStorage />}
          </ol>
        </div>
      </div>
    </div>
  );
}

export default Account;
