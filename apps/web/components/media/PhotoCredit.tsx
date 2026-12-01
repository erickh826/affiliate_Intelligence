import { PEXELS_HOME, type PhotoCreditModel } from '../../lib/licensed-photo';

export default function PhotoCredit({ model }: { model: PhotoCreditModel }) {
  return (
    <>
      <a
        href={model.photoUrl}
        className="text-accent hover:underline"
        target="_blank"
        rel="noopener noreferrer"
      >
        Photo
      </a>{' '}
      by{' '}
      <a
        href={model.photographerUrl}
        className="text-accent hover:underline"
        target="_blank"
        rel="noopener noreferrer"
      >
        {model.photographer}
      </a>{' '}
      on{' '}
      <a
        href={PEXELS_HOME}
        className="text-accent hover:underline"
        target="_blank"
        rel="noopener noreferrer"
      >
        Pexels
      </a>
    </>
  );
}
