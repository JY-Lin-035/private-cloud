import { useState, useEffect, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import Login from './Login';
import Register from './Register';
import Notices from '../../components/Notices';
import { authApi } from '../../api/authApi';
import { fetchPublicFlags, type PublicFlags } from '../../api/publicFlags';

function LoginRegisterPage({ layoutClass = "" }: { layoutClass?: string }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const inviteParam = (searchParams.get('invite') || '').trim();
  const [flipped, setFlipped] = useState(false);
  const [flipPhase, setFlipPhase] = useState<'idle' | 'arm' | 'run'>('idle');
  const flipTimerRef = useRef<number | null>(null);
  const rafRef = useRef<number | null>(null);
  const [showMode, setShowMode] = useState(false);
  const [response, setResponse] = useState<string | string[]>('');
  const [className, setClassName] = useState('');
  const [IN, setIN] = useState(false);
  const [publicFlags, setPublicFlags] = useState<PublicFlags | null>(null);

  useEffect(() => {
    fetchPublicFlags(true)
      .then((flags) => {
        setPublicFlags(flags);
        if (inviteParam && flags.allow_registration) {
          setFlipped(true);
        }
      })
      .catch(() => { /* fail-close: 保持隱藏，後端仍會硬擋 */ });
  }, [inviteParam]);

  const checkSession = async () => {
      try {
        const data = await authApi.checkSession();
        if (data.authenticated) {
          const previousFolderUuid = localStorage.getItem('previousFolderUuid');
          if (!previousFolderUuid) {
            navigate('/');
          } else {
            navigate('/');
          }
        }
      } catch (e) {
        localStorage.clear();
        localStorage.setItem('previousFolderUuid', '');
      }
    };

  useEffect(() => {
    checkSession();
    setTimeout(() => {
      setIN(true);
    }, 1);
  }, [navigate]);

  useEffect(() => {
    return () => {
      if (flipTimerRef.current !== null) {
        window.clearTimeout(flipTimerRef.current);
      }
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
      }
    };
  }, []);

  const triggerFlip = (nextFlipped: boolean) => {
    if (nextFlipped === flipped) return;
    if (flipTimerRef.current !== null) {
      window.clearTimeout(flipTimerRef.current);
    }
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
    }
    // Phase 1 ('arm'): mount 3D layers at the current angle WITHOUT transition-transform
    // so the starting angle (-180deg on Register, 0deg on Login) commits immediately
    // instead of transitioning from `transform: none`.
    setFlipPhase('arm');
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = requestAnimationFrame(() => {
        // Phase 2 ('run'): enable transition-transform and flip to target angle
        setFlipPhase('run');
        setFlipped(nextFlipped);
        rafRef.current = null;
      });
    });
    flipTimerRef.current = window.setTimeout(() => {
      // Phase 3 ('idle'): drop 3D transform back to pure 2D for crisp subpixel text
      setFlipPhase('idle');
      flipTimerRef.current = null;
    }, 840);
  };

  const is3D = flipPhase !== 'idle';

  const handleNotice = (res: string | string[], cn: string) => {
    setClassName(cn);
    setResponse(res);
    setShowMode(true);
  };

  const handleClose = () => {
    setShowMode(false);
  };

  return (
    <div className={`flex items-center justify-center ${layoutClass}`}>
      <Notices
        inputShow={false}
        folderName=""
        notices={response}
        showMode={showMode}
        className={className}
        onClose={handleClose}
      />

      <div
        className={`w-[90vw] sm:w-[70vw] md:w-[40vw] lg:w-[25vw] xl:w-[20vw] max-w-[370px] min-w-[280px] transition-[height,opacity] duration-[800ms] ease-in-out ${
          is3D ? '[perspective:1200px]' : ''
        } ${flipped ? 'h-[650px]' : 'h-[420px]'} ${IN ? 'opacity-100' : 'opacity-0'}`}
      >
        <div
          className={`relative w-full h-full ${
            flipPhase === 'run' ? 'transition-transform duration-[800ms] ease-in-out' : ''
          } ${
            is3D
              ? `[transform-style:preserve-3d] ${
                  flipped ? '[transform:rotateY(-180deg)]' : '[transform:rotateY(0deg)]'
                }`
              : ''
          }`}
        >
          <Login
            onFlip={() => triggerFlip(true)}
            onNotice={handleNotice}
            allowRegistration={publicFlags?.allow_registration ?? false}
            active={!flipped}
            animating={is3D}
          />

          <Register
            onFlip={() => triggerFlip(false)}
            onNotice={handleNotice}
            flags={publicFlags}
            initialInvite={inviteParam}
            active={flipped}
            animating={is3D}
          />
        </div>
      </div>
    </div>
  );
}

export default LoginRegisterPage;
