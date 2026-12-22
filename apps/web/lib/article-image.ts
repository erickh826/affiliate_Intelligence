import fs from 'fs';
import path from 'path';
import { articleCoverAlt, coverImagePath } from './cover';
import { photoCreditFromFields, type PhotoCreditModel } from './licensed-photo';
import type { Frontmatter } from './mdx';

export interface DisplayImage {
  src: string;
  alt: string;
  credit: PhotoCreditModel | null;
}

const PUBLIC_DIR = path.resolve(process.cwd(), 'public');

export function resolveArticleImage(
  frontmatter: Pick<Frontmatter, 'image'>,
): string | null {
  const raw = frontmatter.image?.trim();
  if (
    !raw ||
    !raw.startsWith('/') ||
    raw.includes('..') ||
    raw.includes('\\')
  ) {
    return null;
  }

  const resolved = path.resolve(PUBLIC_DIR, `.${raw}`);
  if (!resolved.startsWith(`${PUBLIC_DIR}${path.sep}`)) return null;
  if (!fs.existsSync(resolved)) return null;

  try {
    if (!fs.statSync(resolved).isFile()) return null;
  } catch {
    return null;
  }

  return raw;
}

export function articleDisplayImage(
  frontmatter: Pick<
    Frontmatter,
    | 'image'
    | 'image_alt'
    | 'image_credit'
    | 'image_credit_url'
    | 'image_source_url'
    | 'title'
    | 'slug'
    | 'category'
  >,
): DisplayImage {
  const file = resolveArticleImage(frontmatter);
  const brandedAlt = articleCoverAlt(frontmatter.title, frontmatter.slug);
  if (!file) {
    return {
      src: coverImagePath(frontmatter.category, frontmatter.slug),
      alt: brandedAlt,
      credit: null,
    };
  }
  const alt = frontmatter.image_alt?.trim() || brandedAlt;
  return {
    src: file,
    alt,
    credit: photoCreditFromFields({
      photographer: frontmatter.image_credit,
      photographerUrl: frontmatter.image_credit_url,
      photoUrl: frontmatter.image_source_url,
    }),
  };
}
