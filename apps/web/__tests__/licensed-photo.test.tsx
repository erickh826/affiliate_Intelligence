import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import PhotoCredit from '../components/media/PhotoCredit';
import { articleDisplayImage } from '../lib/article-image';
import { localMediaSrc, photoCreditFromFields } from '../lib/licensed-photo';
import type { Frontmatter } from '../lib/mdx';

function frontmatter(overrides: Partial<Frontmatter> = {}): Frontmatter {
  return {
    title: 'Best AI Writing Tools',
    description: 'Compare writing tools.',
    slug: 'best-ai-writing-tools',
    category: 'ai-writing',
    intent: 'comparison',
    published_at: '2026-05-17',
    last_reviewed: '2026-05-17',
    author: 'Editorial Team',
    affiliate_partner: null,
    schema_type: 'Article',
    ...overrides,
  };
}

describe('licensed photo credits', () => {
  it('keeps pexels profile and photo links and drops other hosts', () => {
    const credit = photoCreditFromFields({
      photographer: 'Ada Lovelace',
      photographerUrl: 'https://www.pexels.com/@ada',
      photoUrl: 'https://www.pexels.com/photo/sample-2/',
    });
    expect(credit?.photographer).toBe('Ada Lovelace');
    expect(credit?.photographerUrl).toContain('https://www.pexels.com/@ada');
    expect(credit?.photoUrl).toContain(
      'https://www.pexels.com/photo/sample-2/',
    );
    expect(
      photoCreditFromFields({
        photographer: 'Ada Lovelace',
        photographerUrl: 'https://evil.example/@ada',
        photoUrl: 'https://www.pexels.com/photo/sample-2/',
      }),
    ).toBeNull();
    expect(
      photoCreditFromFields({
        photographer: 'Ada Lovelace',
        photographerUrl: 'javascript:alert(1)',
        photoUrl: 'https://www.pexels.com/photo/sample-2/',
      }),
    ).toBeNull();
  });

  it('only allows stored article media paths', () => {
    expect(
      localMediaSrc('/media/ai-writing/best-ai-writing-tools/cover.jpg'),
    ).toBe('/media/ai-writing/best-ai-writing-tools/cover.jpg');
    expect(localMediaSrc('/media/ai-writing/slug/body-2.webp')).toBe(
      '/media/ai-writing/slug/body-2.webp',
    );
    expect(localMediaSrc('https://images.pexels.com/photo.jpg')).toBeNull();
    expect(localMediaSrc('/media/../package.json')).toBeNull();
  });

  it('renders the photographer, the photo page, and Pexels', () => {
    const html = renderToStaticMarkup(
      <PhotoCredit
        model={{
          photographer: 'Ada Lovelace',
          photographerUrl: 'https://www.pexels.com/@ada',
          photoUrl: 'https://www.pexels.com/photo/sample-2/',
        }}
      />,
    );
    expect(html).toContain('Ada Lovelace');
    expect(html).toContain('https://www.pexels.com/@ada');
    expect(html).toContain('https://www.pexels.com/photo/sample-2/');
    expect(html).toContain('https://www.pexels.com');
    expect(html).toContain('>Pexels<');
  });

  it('uses a stored cover and falls back when the file is missing', () => {
    const file = path.resolve(
      process.cwd(),
      'public/media/ai-writing/vitest-licensed-cover/cover.jpg',
    );
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, Buffer.from([0xff, 0xd8, 0xff, 0x00]));
    try {
      const found = articleDisplayImage(
        frontmatter({
          image: '/media/ai-writing/vitest-licensed-cover/cover.jpg',
          image_alt: 'Person writing on a laptop',
          image_credit: 'Ada Lovelace',
          image_credit_url: 'https://www.pexels.com/@ada',
          image_source_url: 'https://www.pexels.com/photo/sample-2/',
        }),
      );
      expect(found.src).toBe(
        '/media/ai-writing/vitest-licensed-cover/cover.jpg',
      );
      expect(found.alt).toBe('Person writing on a laptop');
      expect(found.credit?.photographer).toBe('Ada Lovelace');
    } finally {
      fs.rmSync(path.dirname(file), { recursive: true, force: true });
      for (const dir of [
        path.dirname(path.dirname(file)),
        path.dirname(path.dirname(path.dirname(file))),
      ]) {
        if (fs.existsSync(dir) && fs.readdirSync(dir).length === 0) {
          fs.rmdirSync(dir);
        }
      }
    }

    const missing = articleDisplayImage(
      frontmatter({
        image: '/media/ai-writing/missing-cover/cover.jpg',
        image_credit: 'Ada Lovelace',
        image_credit_url: 'https://www.pexels.com/@ada',
        image_source_url: 'https://www.pexels.com/photo/sample-2/',
      }),
    );
    expect(missing.src).toBe('/cover/ai-writing/best-ai-writing-tools');
    expect(missing.credit).toBeNull();
    expect(missing.alt.toLowerCase()).toContain('best ai writing tools');
  });
});
