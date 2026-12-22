import type { ComponentPropsWithoutRef } from 'react';
import Image from 'next/image';
import AffiliateCTA from '../components/AffiliateCTA';
import PhotoCredit from '../components/media/PhotoCredit';
import { getProgram } from './affiliates';
import { ctaFromProgram } from './cta_injector';
import { localMediaSrc, photoCreditFromFields } from './licensed-photo';

type HeadingProps = ComponentPropsWithoutRef<'h2'>;
type SubheadingProps = ComponentPropsWithoutRef<'h3'>;

function ArticleAffiliateCTA({ partner }: { partner?: string }) {
  const cta = ctaFromProgram(getProgram(partner));
  if (!cta) return null;
  return <AffiliateCTA placement="inline" {...cta} />;
}

function ArticleImage({
  src,
  alt,
  credit,
  creditUrl,
  sourceUrl,
}: {
  src?: string;
  alt?: string;
  credit?: string;
  creditUrl?: string;
  sourceUrl?: string;
}) {
  const local = localMediaSrc(src);
  if (!local) return null;
  const model = photoCreditFromFields({
    photographer: credit,
    photographerUrl: creditUrl,
    photoUrl: sourceUrl,
  });
  return (
    <figure className="not-prose my-8">
      <div className="relative aspect-[1200/627] overflow-hidden rounded-xl border border-border bg-surface">
        <Image
          src={local}
          alt={alt?.trim() || 'Licensed stock photo'}
          fill
          sizes="(min-width: 1024px) 720px, 100vw"
          className="object-cover"
        />
      </div>
      {model ? (
        <figcaption className="mt-2 text-sm text-secondary">
          <PhotoCredit model={model} />
        </figcaption>
      ) : null}
    </figure>
  );
}

export const mdxComponents = {
  h1: () => null,
  h2: ({ children, ...props }: HeadingProps) => {
    if (
      typeof children === 'string' &&
      children === 'Frequently Asked Questions'
    ) {
      return null;
    }
    return (
      <h2 {...props} tabIndex={-1} className="scroll-mt-28 font-display">
        {children}
      </h2>
    );
  },
  h3: ({ children, ...props }: SubheadingProps) => (
    <h3 {...props} tabIndex={-1} className="scroll-mt-28 font-display">
      {children}
    </h3>
  ),
  AffiliateCTA: ArticleAffiliateCTA,
  Image: ArticleImage,
};
