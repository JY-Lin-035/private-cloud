import { AADS_UNIT_ID } from '../config/api';

export default function AAdsBanner() {
  if (!AADS_UNIT_ID) return null;

  return (
    <div className='w-full py-4 px-4'>
      <div
        id='frame'
        style={{ width: '100%', margin: 'auto', position: 'relative', zIndex: 10 }}
      >
        <iframe
          data-aa={AADS_UNIT_ID}
          src={`https://acceptable.a-ads.com/${AADS_UNIT_ID}/?size=Adaptive`}
          referrerPolicy='origin'
          title='Sponsored Advertisement'
          style={{
            border: 0,
            padding: 0,
            width: '70%',
            minWidth: '300px',
            maxWidth: '970px',
            height: 'auto',
            overflow: 'hidden',
            display: 'block',
            margin: 'auto',
          }}
        />
      </div>
    </div>
  );
}
